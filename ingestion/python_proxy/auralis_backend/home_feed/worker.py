from __future__ import annotations

from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable
import logging
import json
import os
import socket
import threading
import time

from ..domain.catalog import catalog_text_cache
from ..contracts import SearchRequest
from ..discovery.signals import build_taste_profile
from ..discovery.inventory import candidate_inventory_from_payload
from .candidate_supply import CandidateSupplyService, exposure_aware_candidate_supply_status
from .composer import ComposeOutcome, HomeFeedComposer, candidate_artist_artwork_repairs
from .contracts import (
    QUEUE_TARGET_DEPTH,
    CANDIDATE_REFRESH_RETRY_SECONDS,
    SUPPLY_IDLE_NO_PROGRESS_RECHECK_SECONDS,
    SUPPLY_IDLE_PROGRESS_RECHECK_SECONDS,
    HomeJobRecord,
    HomeJobStatus,
    HomeJobType,
    home_supply_profile_fingerprint,
    with_home_supply_profile,
)
from .radio_supply import ArtworkSupplyService
from .repositories import HomeRepositorySet, LeaseLost
from .scheduler import HomeJobScheduler


_logger = logging.getLogger(__name__)
HOME_JOB_LEASE_SECONDS = 180.0
HOME_JOB_LEASE_RENEW_SECONDS = 30.0
HOME_ARTWORK_BATCH_LIMIT = 8
_inventory_work_slot = threading.BoundedSemaphore(1)


class RetryableHomeJob(RuntimeError):
    def __init__(self, message: str, *, delay_seconds: float | None = None,
                 payload: dict[str, Any] | None = None, preserve_attempt: bool = False) -> None:
        super().__init__(message)
        self.delay_seconds = delay_seconds
        self.payload = payload
        self.preserve_attempt = preserve_attempt


@dataclass(frozen=True)
class HomeWorkerResult:
    claimed: bool
    job_id: str = ""
    job_type: str = ""
    outcome: str = "idle"


HOME_WORKER_LANES: tuple[tuple[str, tuple[HomeJobType, ...]], ...] = (
    ("interactions", (HomeJobType.RECONCILE_INTERACTION,)),
    ("compose", (HomeJobType.COMPOSE_FEED,)),
    ("candidates", (
        HomeJobType.RECONCILE_SUPPLY,
        HomeJobType.REFRESH_CANDIDATES,
        HomeJobType.REFRESH_RADIO,  # Drain older leases without acquisition.
    )),
    ("artwork", (HomeJobType.REPAIR_ARTWORK,)),
)


class HomeFeedWorker:
    """Durable leased worker for every Home background side effect."""

    def __init__(
        self,
        server: Any,
        *,
        worker_id: str = "",
        job_types: tuple[HomeJobType, ...] = (),
    ) -> None:
        self._server = server
        self._repositories = HomeRepositorySet.from_server(server)
        self._scheduler = HomeJobScheduler(server)
        self._candidate_supply = CandidateSupplyService(server, self._repositories)
        self._artwork_supply = ArtworkSupplyService(server)
        self._composer = HomeFeedComposer(self._repositories)
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:home-feed"
        )
        self._job_types = tuple(job_types)
        self._handlers: dict[HomeJobType, Callable[[HomeJobRecord], None]] = {
            HomeJobType.RECONCILE_INTERACTION: self._reconcile_interaction,
            HomeJobType.RECONCILE_SUPPLY: self._reconcile_supply,
            HomeJobType.REFRESH_CANDIDATES: self._refresh_candidates,
            HomeJobType.REFRESH_RADIO: self._finish_retired_radio_job,
            HomeJobType.REPAIR_ARTWORK: self._repair_artwork,
            HomeJobType.COMPOSE_FEED: self._compose_feed,
        }

    def run_once(self) -> HomeWorkerResult:
        job = self._repositories.jobs.claim_next(
            self._worker_id,
            lease_seconds=HOME_JOB_LEASE_SECONDS,
            job_types=self._job_types,
        )
        if job is None:
            return HomeWorkerResult(claimed=False)
        try:
            handler_result = self._run_with_lease_renewal(
                job, self._handlers[job.job_type]
            )
            if (job.job_type is HomeJobType.COMPOSE_FEED
                    and getattr(handler_result, "reason", "") in {
                        "artifact_too_similar", "artifact_unchanged", "artifact_contract_rejected"}):
                reason = handler_result.reason
                details = ",".join(handler_result.failed_contracts or ())
                trace = getattr(handler_result, "hypothesis_trace", None)
                if trace is not None:
                    trace = {**trace, "feed_outcome": reason, "decisions": [
                        ({**entry, "decision": "selected"} if entry["decision"] == "published" else entry)
                        for entry in trace["decisions"]
                    ]}
                self._repositories.jobs.fail(job.job_id, job.lease_token,
                                             reason + (":" + details if details else ""),
                                             payload=({**job.payload, "home_hypothesis_attempt":
                                                       trace}
                                                      if trace is not None else None))
                return HomeWorkerResult(claimed=True, job_id=job.job_id,
                                        job_type=job.job_type.value, outcome="blocked")
            self._repositories.jobs.complete(job.job_id, job.lease_token)
            if (
                job.job_type is HomeJobType.COMPOSE_FEED
                and bool(getattr(handler_result, "stored", False))
            ):
                try:
                    self._schedule_next_compose_slot(job)
                except Exception:
                    # The completed artifact remains valid. Queue-status/API
                    # reconciliation can safely schedule the missing slot;
                    # never retry a lease that has already been completed.
                    _logger.exception(
                        "[EBB:home-worker] post_compose_replenish_failed job=%s",
                        job.job_id,
                    )
            elif (
                job.job_type
                is HomeJobType.REFRESH_CANDIDATES
                and (
                    bool(getattr(handler_result, "expansion_needed", False))
                    or bool(getattr(handler_result, "retryable", False))
                )
            ):
                try:
                    self._schedule_idle_supply_replenishment(job, handler_result)
                except Exception:
                    _logger.exception(
                        "[EBB:home-worker] post_supply_replenish_failed job=%s",
                        job.job_id,
                    )
            return HomeWorkerResult(
                claimed=True,
                job_id=job.job_id,
                job_type=job.job_type.value,
                outcome="succeeded",
            )
        except RetryableHomeJob as exc:
            self._repositories.jobs.retry(
                job.job_id,
                job.lease_token,
                str(exc),
                delay_seconds=exc.delay_seconds,
                **({"payload": exc.payload} if exc.payload is not None else {}),
                **({"preserve_attempt": True} if exc.preserve_attempt else {}),
            )
            return HomeWorkerResult(
                claimed=True,
                job_id=job.job_id,
                job_type=job.job_type.value,
                outcome="retry",
            )
        except LeaseLost:
            raise
        except Exception as exc:
            _logger.exception(
                "[EBB:home-worker] job=%s type=%s failed",
                job.job_id,
                job.job_type.value,
            )
            self._repositories.jobs.retry(
                job.job_id,
                job.lease_token,
                f"{type(exc).__name__}:{str(exc)[:400]}",
            )
            return HomeWorkerResult(
                claimed=True,
                job_id=job.job_id,
                job_type=job.job_type.value,
                outcome="retry",
            )

    def _run_with_lease_renewal(
        self,
        job: HomeJobRecord,
        handler: Callable[[HomeJobRecord], Any],
    ) -> Any:
        stop = threading.Event()
        lease_lost = threading.Event()

        def renew() -> None:
            while not stop.wait(HOME_JOB_LEASE_RENEW_SECONDS):
                try:
                    self._repositories.jobs.renew_lease(
                        job.job_id,
                        job.lease_token,
                        lease_seconds=HOME_JOB_LEASE_SECONDS,
                    )
                except Exception as exc:
                    lease_lost.set()
                    _logger.error(
                        "[EBB:home-worker] job=%s lease_renewal_failed=%s:%s",
                        job.job_id,
                        type(exc).__name__,
                        str(exc)[:200],
                    )
                    return

        heartbeat = threading.Thread(
            target=renew,
            name=f"home-lease:{job.job_id[:8]}",
            daemon=True,
        )
        heartbeat.start()
        try:
            if job.job_type in {HomeJobType.RECONCILE_SUPPLY, HomeJobType.REFRESH_CANDIDATES}:
                # Snapshot expansion is memory-heavy. Renew waiting leases,
                # serialize bulk refreshes. Compose, artwork and interactions
                # retain their independent lanes and never wait on providers.
                with _inventory_work_slot:
                    if lease_lost.is_set():
                        raise LeaseLost("home job lease lost while waiting for inventory slot")
                    result = handler(job)
            else:
                result = handler(job)
        finally:
            stop.set()
            heartbeat.join(timeout=2.0)
        if lease_lost.is_set():
            raise LeaseLost("home job lease renewal failed")
        return result

    def run_until_idle(self, *, max_jobs: int = 8) -> list[HomeWorkerResult]:
        output: list[HomeWorkerResult] = []
        for _ in range(max(1, min(int(max_jobs or 1), 32))):
            result = self.run_once()
            if not result.claimed:
                break
            output.append(result)
        return output

    @staticmethod
    def _request(job: HomeJobRecord) -> SearchRequest:
        payload = dict(job.payload or {})
        request = dict(payload.get("request") or {})
        request["user_scope_id"] = job.user_scope_id
        return SearchRequest(**request)

    def _reconcile_interaction(self, job: HomeJobRecord) -> None:
        from ..contracts import RecommendationInteractionEventRequest
        from ..recommend.maintenance_runtime import _apply_interaction_followup
        request = dict(job.payload.get("request") or {})
        request["user_scope_id"] = job.user_scope_id
        _apply_interaction_followup(
            RecommendationInteractionEventRequest(**request),
            str(job.payload["event_id"]), retry_errors=True,
        )

    def _reconcile_supply(self, job: HomeJobRecord) -> None:
        from ..memory_runtime import memory_operation
        with memory_operation("inventory", correlation=job.job_id):
            self._check_supply(
                self._request(job),
                self._repositories.state.reconcile(job.user_scope_id),
                reason=str(job.payload.get("reason") or "serve_replenish"),
            )

    def _check_supply(self, request: Any, state: Any, *, reason: str) -> None:
        scope = state.user_scope_id
        profile = home_supply_profile_fingerprint(scope)
        foreground = reason in {"pull_to_refresh", "launch_missing_successor"}
        if foreground and not state.ready_artifact_ids:
            # A user's missing feed outranks optional account/guest maintenance.
            # Reprioritize the same singleton; provider cooldowns remain owned
            # by acquisition, not this HTTP request.
            self._scheduler.candidates(
                request, reason="foreground_refresh", profile_fingerprint=profile,
                generation_hint=f"demand:{getattr(request, 'refresh_token', '') or int(time.time() // 300)}",
            )
        # Never compose a post-cutover feed from a request-profile fragment.
        # If the stable account supply does not exist yet, its consolidation
        # job is the only valid next step.
        fresh_candidate = self._repositories.candidates.latest_fresh(
            scope,
            profile_fingerprint=profile,
        )
        candidate = fresh_candidate or self._repositories.candidates.latest_usable(
            scope,
            profile_fingerprint=profile,
        )
        if candidate is not None and fresh_candidate is None:
            _logger.warning("Home using expired supply snapshot=%s age_seconds=%d",
                            candidate.snapshot_id, max(0, time.time() - candidate.generated_at))
        candidate_inventory = (
            candidate_inventory_from_payload(dict(candidate.payload or {}))
            if candidate is not None
            else None
        )
        first_feed = state.active_version == 0 and not state.ready_artifact_ids
        if candidate_inventory is None or not candidate_inventory.ready_for_home(first_feed=first_feed):
            active = self._repositories.jobs.has_active(
                scope,
                job_types=(HomeJobType.REFRESH_CANDIDATES,),
                ignore_delayed_idle=True,
            )
            retry_initial = (not state.active_artifact_id and
                             bool(getattr(request, "force_refresh", False)) and
                             not self._repositories.jobs.has_runnable(
                                 scope, job_types=(HomeJobType.REFRESH_CANDIDATES,)))
            if not active or retry_initial:
                # Explicit Retry on a never-published Home must consume the
                # current signals instead of waiting on a delayed stale job.
                # Singleton replacement preserves leased work; the provider
                # circuit/backoff still governs every acquisition request.
                self._scheduler.candidates(
                    request,
                    reason="candidate_inventory_refresh",
                    profile_fingerprint=profile,
                    generation_hint=(f"initial-retry:{int(time.time() // 300)}"
                                     if retry_initial else ""),
                )
            return
        if reason == "background_prepare" and any(
            getattr(request, key, None)
            for key in ("recent_track_ids", "top_track_ids", "last_played_tracks",
                        "library_track_ids", "artist_hints", "playlist_names")
        ) and not self._repositories.jobs.has_active(
            scope, job_types=(HomeJobType.REFRESH_CANDIDATES,), ignore_delayed_idle=True,
        ):
            # Listening/library changes need to enter durable supply even
            # while the old inventory is fresh and the ready queue is full.
            # Coalesce terminal attempts too: one refresh per five-minute
            # window, no provider work or active-feed promotion here.
            self._scheduler.candidates(
                request, reason="signal_reconcile", profile_fingerprint=profile,
                generation_hint=f"signals:{int(time.time() // (5 * 60))}",
                coalesce_terminal=True,
            )
        if fresh_candidate is None and not self._repositories.jobs.has_active(
            scope,
            job_types=(HomeJobType.REFRESH_CANDIDATES,),
            ignore_delayed_idle=True,
        ):
            # Verified facts remain usable, but expiry is a real refresh
            # deadline. Coalesce all requests in one bounded retry window so
            # stale supply cannot either suppress acquisition or flood it.
            refresh_window = int(time.time() // CANDIDATE_REFRESH_RETRY_SECONDS)
            self._scheduler.candidates(
                request,
                reason="candidate_revalidation_due",
                profile_fingerprint=profile,
                generation_hint=(
                    f"revalidate:{candidate.snapshot_id}:{refresh_window}"
                ),
                coalesce_terminal=True,
            )
        elif (
            fresh_candidate is not None
            and bool(
                exposure_aware_candidate_supply_status(
                    candidate_inventory,
                    repositories=self._repositories,
                    user_scope_id=scope,
                )["expansion_needed"]
            )
            and not self._repositories.jobs.has_active(
                scope,
                job_types=(HomeJobType.REFRESH_CANDIDATES,),
                ignore_delayed_idle=True,
            )
        ):
            expansion_window = int(time.time() // (15 * 60))
            self._scheduler.candidates(
                request,
                reason="candidate_reserve_replenish",
                profile_fingerprint=profile,
                generation_hint=(
                    f"reserve:{candidate.snapshot_id}:{expansion_window}"
                ),
                coalesce_terminal=True,
            )
        if len(state.ready_artifact_ids) >= QUEUE_TARGET_DEPTH:
            return
        self._scheduler.compose(
            request,
            reason=reason,
            profile_fingerprint=profile,
            candidate_snapshot_id=candidate.snapshot_id,
        )

    @catalog_text_cache()
    def _refresh_candidates(self, job: HomeJobRecord) -> Any:
        reason = str((job.payload or {}).get("reason") or "candidate_refresh")
        idle = reason == "idle_reserve_enrichment"
        # Legacy guest jobs can survive a deployment. Guest Home consumes
        # shared charts and browser history, never private idle reserves.
        if idle and (job.user_scope_id == "guest" or job.user_scope_id.startswith("guest:")):
            return None
        started = time.perf_counter()
        request = self._request(job)
        taste = build_taste_profile(self._server, request)
        taste = with_home_supply_profile(taste)
        outcome = self._candidate_supply.refresh(
            taste,
            force=reason in {
                "candidate_inventory_refresh",
                "candidate_revalidation_due",
                "candidate_reserve_replenish",
                "inventory_replenish",
                "signal_reconcile",
                "release_metadata_replenish",
                "idle_reserve_enrichment",
                "foreground_refresh",
                "compose_novelty_replenish",
            },
        )
        print(
            "[EBB:home-worker] "
            f"type=candidates scope={job.user_scope_id} ready={outcome.ready} "
            f"candidates={outcome.candidate_count} scheduled={outcome.scheduled_requests} "
            f"progress={outcome.made_progress} expansion={outcome.expansion_needed} "
            f"snapshot={outcome.snapshot_id or '-'} outcome={outcome.reason} "
            f"elapsed_ms={int((time.perf_counter() - started) * 1000)}",
            flush=True,
        )
        if not outcome.ready:
            if not idle and job.attempts < job.max_attempts:
                raise RetryableHomeJob(
                    outcome.reason,
                    delay_seconds=(
                        outcome.retry_after_seconds
                        if outcome.retry_after_seconds or not outcome.made_progress
                        else None
                    ),
                )
            return outcome
        self._schedule_candidate_artist_artwork(
            request,
            outcome.snapshot_id,
            taste.profile_key,
            taste=taste,
        )
        state = self._repositories.state.reconcile(job.user_scope_id)
        current_artifacts = [
            self._repositories.artifacts.get(artifact_id)
            for artifact_id in (
                ([state.active_artifact_id] if state.active_artifact_id else [])
                + list(state.ready_artifact_ids)
            )
        ]
        already_materialized = any(
            record is not None
            and record.candidate_snapshot_id == outcome.snapshot_id
            for record in current_artifacts
        )
        if not outcome.made_progress and already_materialized:
            # A maintenance attempt that added no usable identities cannot
            # create another supply revision. Existing supply is allocated by
            # compose epochs, so do not restart radio/provider work here. A
            # bounded retry may continue deficient acquisition, after which
            # the idle scheduler owns the next check.
            if not idle and outcome.expansion_needed and job.attempts < job.max_attempts:
                raise RetryableHomeJob(
                    "candidate_reserve_replenish",
                    delay_seconds=(
                        outcome.retry_after_seconds
                        or SUPPLY_IDLE_NO_PROGRESS_RECHECK_SECONDS
                    ),
                )
            return outcome
        if len(
            self._repositories.state.reconcile(
                job.user_scope_id
            ).ready_artifact_ids
        ) < QUEUE_TARGET_DEPTH:
            self._scheduler.compose(
                request,
                reason="candidate_snapshot_ready",
                profile_fingerprint=taste.profile_key,
                candidate_snapshot_id=outcome.snapshot_id,
            )
        # Readiness publishes immediately, while this same bounded durable job
        # continues filling deficient reserve partitions. The final attempt
        # always completes so optional expansion can never become an infinite
        # feed-preparation loop.
        if not idle and outcome.expansion_needed and job.attempts < job.max_attempts:
            raise RetryableHomeJob(
                "candidate_reserve_replenish",
                delay_seconds=outcome.retry_after_seconds,
            )
        return outcome

    def _schedule_candidate_artist_artwork(
        self,
        request: SearchRequest,
        snapshot_id: str,
        profile_fingerprint: str,
        taste: Any = None,
    ) -> None:
        if not snapshot_id:
            return
        record = self._repositories.candidates.get(snapshot_id)
        if record is None:
            return
        candidate = candidate_inventory_from_payload(dict(record.payload or {}))
        if candidate is None:
            return
        artwork_records = candidate_artist_artwork_repairs(
            candidate,
            self._server,
            limit=160,
            taste=taste,
        )
        if artwork_records:
            offset = (
                int(time.time() // (15 * 60)) * HOME_ARTWORK_BATCH_LIMIT
            ) % len(artwork_records)
            artwork_records = artwork_records[offset:] + artwork_records[:offset]
        scheduled = 0
        for artist in artwork_records:
            result = self._scheduler.artwork(
                request,
                artist,
                profile_fingerprint=profile_fingerprint,
            )
            if result.status in {
                HomeJobStatus.PENDING,
                HomeJobStatus.RETRY,
                HomeJobStatus.RUNNING,
            }:
                scheduled += 1
                if scheduled >= HOME_ARTWORK_BATCH_LIMIT:
                    break

    @staticmethod
    def _finish_retired_radio_job(job: HomeJobRecord) -> None:
        # Older workers may have left leases for the retired Home shelf.
        return None

    def _schedule_idle_supply_replenishment(
        self,
        job: HomeJobRecord,
        outcome: Any,
    ) -> None:
        """Keep deficient reserves warm without an unbounded request loop."""

        # One optional follow-up per active refresh. A fresh generation key
        # must never reset the retry budget for an idle job.
        if (job.user_scope_id == "guest" or job.user_scope_id.startswith("guest:")
                or (job.payload or {}).get("reason") == "idle_reserve_enrichment"
                or getattr(outcome, "reason", "") == "no_scheduled_candidate_work"):
            return
        made_progress = bool(getattr(outcome, "made_progress", False))
        delay = (
            SUPPLY_IDLE_PROGRESS_RECHECK_SECONDS
            if made_progress
            else max(
                int(getattr(outcome, "retry_after_seconds", 0) or 0),
                SUPPLY_IDLE_NO_PROGRESS_RECHECK_SECONDS,
            )
        )
        run_after = time.time() + delay
        snapshot_id = str(getattr(outcome, "snapshot_id", "") or "").strip()
        generation = f"idle:{snapshot_id or job.job_id}:{int(run_after)}"
        request = self._request(job)
        # Maintenance must not inherit a completed UI refresh and promote its
        # downstream candidate/radio jobs as fresh interactive demand.
        request.force_refresh = False
        request.prefer_fresh_rows = False
        request.promote_ready_on_launch = False
        request.refresh_token = ""
        profile = home_supply_profile_fingerprint(job.user_scope_id)
        self._scheduler.candidates(
            request,
            reason="idle_reserve_enrichment",
            profile_fingerprint=profile,
            generation_hint=generation,
            run_after=run_after,
        )

    def _repair_artwork(self, job: HomeJobRecord) -> None:
        # Legacy generation jobs are obsolete. Home uses a shared cover library.
        if (job.payload or {}).get("mix_image"):
            return
        editorial = (job.payload or {}).get("mix_editorial")
        if isinstance(editorial, dict):
            from ..discovery.home_collections import prepare_mix_editorial

            prepare_mix_editorial(self._server, editorial)
            return
        request = self._request(job)
        record = dict((job.payload or {}).get("artist") or {})
        outcome = self._artwork_supply.repair(record)
        if not outcome:
            # A missing portrait keeps its own durable retry.
            retry_after = getattr(outcome, "retry_after", None)
            delay = max(float(retry_after) - time.time(), 1.0) if retry_after else 15 * 60
            payload = dict(job.payload or {})
            payload["artist"] = getattr(outcome, "record", record)
            raise RetryableHomeJob(
                "artist_artwork_" + str(getattr(outcome, "stage", "unavailable")),
                delay_seconds=delay, payload=payload,
                preserve_attempt=bool(getattr(outcome, "deferred", False)),
            )
        candidate = self._repositories.candidates.latest_reference(
            job.user_scope_id,
            profile_fingerprint=home_supply_profile_fingerprint(job.user_scope_id),
        )
        if candidate is not None:
            self._scheduler.compose(
                request,
                reason="artist_artwork_reconcile",
                profile_fingerprint=candidate.profile_fingerprint,
                candidate_snapshot_id=candidate.snapshot_id,
            )

    @catalog_text_cache()
    def _compose_feed(self, job: HomeJobRecord) -> Any:
        started = time.perf_counter()
        # The composer repeats this check at commit time. This cheap guard
        # avoids decoding immutable supply when no ready slot is requested.
        state = self._repositories.state.reconcile(job.user_scope_id)
        if len(state.ready_artifact_ids) >= QUEUE_TARGET_DEPTH:
            return ComposeOutcome(reason="queue_full")
        request = self._request(job)
        taste = build_taste_profile(self._server, request)
        requested_candidate_snapshot_id = str(
            (job.payload or {}).get("candidate_snapshot_id") or ""
        )
        allocation_epoch = max(
            int((job.payload or {}).get("allocation_epoch") or 0),
            0,
        )
        stable_profile = home_supply_profile_fingerprint(job.user_scope_id)
        # The slot job is demand-owned. Consume the newest immutable supply
        # available when it actually runs rather than the snapshot that first
        # noticed the missing slot.
        candidate_record = (
            self._repositories.candidates.latest_reference(
                job.user_scope_id,
                profile_fingerprint=stable_profile,
                require_fresh=True,
            )
            or self._repositories.candidates.latest_reference(
                job.user_scope_id,
                profile_fingerprint=stable_profile,
            )
            or self._repositories.candidates.reference(requested_candidate_snapshot_id)
        )
        if (
            candidate_record is not None
            and candidate_record.profile_fingerprint != stable_profile
        ):
            # Drain pre-cutover compose jobs without allowing them to publish
            # another legacy-profile feed.
            self._scheduler.candidates(
                request,
                reason="candidate_inventory_refresh",
                profile_fingerprint=stable_profile,
                generation_hint="legacy-compose-cutover",
            )
            return None
        candidate_snapshot_id = (
            candidate_record.snapshot_id if candidate_record is not None else ""
        )
        outcome = self._composer.compose(
            taste,
            reason=str((job.payload or {}).get("reason") or "background_prepare"),
            candidate_snapshot_id=candidate_snapshot_id,
            allocation_epoch=allocation_epoch,
            server=self._server,
        )
        print(
            "[EBB:home-worker] "
            f"type=compose scope={job.user_scope_id} stored={outcome.stored} "
            f"artifact={outcome.artifact_id or '-'} outcome={outcome.reason} "
            f"failures={','.join(outcome.failed_contracts) or '-'} "
            f"elapsed_ms={int((time.perf_counter() - started) * 1000)}",
            flush=True,
        )
        if outcome.reason in {
            "candidate_snapshot_missing",
            "candidate_snapshot_invalid",
        }:
            # The slot consumes the latest stable-profile generation. Never
            # fall back to a legacy-profile payload merely because it was the
            # first request that noticed the missing queue slot.
            if (
                self._repositories.candidates.latest_reference(
                    job.user_scope_id,
                    profile_fingerprint=stable_profile,
                )
                is not None
            ):
                return outcome
            self._scheduler.candidates(
                request,
                reason="inventory_replenish",
                profile_fingerprint=taste.profile_key,
                generation_hint=f"compose-missing:{job.job_id}",
            )
            return outcome
        if outcome.reason == "artifact_contract_rejected":
            failures = tuple(outcome.failed_contracts or ())
            needs_candidates = any(
                row in value
                for value in failures
                for row in ("featured_new_albums", "recommended_albums", "made_for_you")
            )
            if needs_candidates:
                candidate = self._repositories.candidates.reference(
                    outcome.candidate_snapshot_id
                )
                self._scheduler.candidates(
                    request,
                    reason="inventory_replenish",
                    profile_fingerprint=(
                        candidate.profile_fingerprint
                        if candidate is not None
                        else taste.profile_key
                    ),
                    generation_hint=f"compose-shortage:{job.job_id}",
                )
            return outcome
        if outcome.reason == "supply_pair_consumed":
            return outcome
        if outcome.reason in {"artifact_unchanged", "artifact_too_similar"}:
            latest_candidate = (
                self._repositories.candidates.latest_reference(
                    job.user_scope_id,
                    profile_fingerprint=stable_profile,
                    require_fresh=True,
                )
                or self._repositories.candidates.latest_reference(
                    job.user_scope_id,
                    profile_fingerprint=stable_profile,
                )
            )
            if latest_candidate is not None and latest_candidate.snapshot_id != outcome.candidate_snapshot_id:
                # Supply advanced while this slot was composing. Retry this
                # same durable job once with the newer immutable inputs rather
                # than enqueueing another compose generation.
                raise RetryableHomeJob("compose_supply_advanced", delay_seconds=0.0)
            # Publish no weak artifact. Wake the existing bounded acquisition
            # owner rather than waiting on an unrelated idle timer or spinning
            # composition against unchanged inputs.
            self._scheduler.candidates(
                request, reason="compose_novelty_replenish",
                profile_fingerprint=stable_profile,
                generation_hint=f"novelty:{candidate_snapshot_id}:{allocation_epoch}",
                coalesce_terminal=True,
            )
            return outcome
        if outcome.reason == "state_commit_conflict":
            raise RetryableHomeJob(outcome.reason)
        if outcome.stored and outcome.editorial_seed:
            seed = outcome.editorial_seed
            generation = f"mix-editorial:{seed['key']}:{int(time.time() // 86400)}"
            try:
                self._repositories.jobs.enqueue_coalesced(
                    "shared-home-editorial", HomeJobType.REPAIR_ARTWORK,
                    generation, payload={"mix_editorial": seed},
                    priority=12, max_attempts=1,
                )
            except Exception as exc:
                # A published feed stays successful if optional styling fails.
                print(f"[EBB:home-worker] editorial_enqueue={type(exc).__name__}", flush=True)
        return outcome

    def _schedule_next_compose_slot(self, job: HomeJobRecord) -> None:
        """Replenish only after the current compose lease is terminal."""

        state = self._repositories.state.reconcile(job.user_scope_id)
        if len(state.ready_artifact_ids) >= QUEUE_TARGET_DEPTH:
            return
        stable_profile = home_supply_profile_fingerprint(job.user_scope_id)
        candidate = (
            self._repositories.candidates.latest_reference(
                job.user_scope_id,
                profile_fingerprint=stable_profile,
                require_fresh=True,
            )
            or self._repositories.candidates.latest_reference(
                job.user_scope_id,
                profile_fingerprint=stable_profile,
            )
        )
        candidate_snapshot_id = (
            candidate.snapshot_id
            if candidate is not None
            else str((job.payload or {}).get("candidate_snapshot_id") or "").strip()
        )
        if not candidate_snapshot_id:
            return
        self._scheduler.compose(
            self._request(job),
            reason="ready_queue_next_allocation",
            profile_fingerprint=stable_profile,
            candidate_snapshot_id=candidate_snapshot_id,
            allocation_epoch=(
                state.active_version + len(state.ready_artifact_ids) + 1
            ),
        )


def run_home_feed_lanes(
    server: Any,
    *,
    max_jobs: int = 8,
    worker_id_prefix: str = "",
) -> list[HomeWorkerResult]:
    """Run independent Home lanes concurrently with one owner per lane.

    Provider work may be slow, but it can no longer hold the local composer or
    artwork repair behind it. Each account remains serialized within a lane by
    the durable repository lease.
    """

    remaining = max(1, min(int(max_jobs or 1), 32))
    prefix = worker_id_prefix or f"{socket.gethostname()}:{os.getpid()}:home-feed"
    workers = [
        HomeFeedWorker(
            server,
            worker_id=f"{prefix}:{lane}",
            job_types=job_types,
        )
        for lane, job_types in HOME_WORKER_LANES
    ]
    output: list[HomeWorkerResult] = []
    with ThreadPoolExecutor(
        max_workers=len(workers),
        thread_name_prefix="home-feed-lane",
    ) as executor:
        while remaining > 0:
            # Always inspect every lane. Truncating the final round to the
            # first N lanes could starve candidate/radio work whenever the
            # earlier compose lane happened to be idle.
            results = list(executor.map(lambda worker: worker.run_once(), workers))
            claimed = [result for result in results if result.claimed]
            if not claimed:
                break
            output.extend(claimed)
            remaining -= len(claimed)
    return output
