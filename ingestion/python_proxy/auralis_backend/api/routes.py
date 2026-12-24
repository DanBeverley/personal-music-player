from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request, Response

from .media_runtime import (
    MediaService,
    familiar_tracks,
)
from .assistant_runtime import AssistantService
from .assistant_auth import account_scope, assistant_scope, assistant_work
from .playback_window import deliver_playback_window, prepare_playback_window
from .playback_metrics import PlaybackMetric, record_playback_metric
from .stream_runtime import (
    download_audio as download_audio_runtime,
    playback_resolve as playback_resolve_runtime,
    stream_audio as stream_audio_runtime,
    playback_delivery_report,
    dispatch_playback_stream,
)
from ..recognition.service import RecognitionService
from ..charts import ChartsService, get_charts_service
from ..releases import NewReleasesService, get_new_releases_service
from ..recommend.service import RecommendationService
from ..search.catalog_pipeline import (
    catalog_import_coverage_report,
    load_catalog_acceptance_fixtures,
)
from ..search.service import SearchService
from ..storage.artist_artwork import ARTWORK_SIZES, read_artist_artwork, read_entity_artwork
from ..contracts import (
    AssistantChatRequest,
    AssistantSessionCreateRequest,
    AssistantSessionUpdateRequest,
    DownloadRequest,
    FamiliarTracksRequest,
    HistorySeedRequest,
    LyricsMeaningRequest,
    RecommendationInteractionEventRequest,
    RecommendationModelTrainRequest,
    RecommendationPreferencesRequest,
    RecommendationSearchEventRequest,
    SearchRequest,
    PlaybackResolveRequest,
    PrepareSessionRequest,
    RelatedTracksRequest,
)

router = APIRouter()

_server = None
_search_service = None
_recommendation_service = None
_assistant_service = None
_media_service = None
_recognition_service = None
_charts_service = None
_new_releases_service = None


def configure_router(server) -> None:
    global _server
    global _search_service
    global _recommendation_service
    global _assistant_service
    global _media_service
    global _recognition_service
    global _charts_service
    global _new_releases_service
    _server = server
    _search_service = SearchService(server)
    _recommendation_service = RecommendationService(server)
    _assistant_service = AssistantService(server)
    _media_service = MediaService(server)
    _recognition_service = RecognitionService(server)
    _charts_service = get_charts_service(server)
    _new_releases_service = get_new_releases_service(server)


def _require_server():
    if _server is None:
        raise RuntimeError("Router server runtime has not been configured")
    return _server


def _require_search_service() -> SearchService:
    if _search_service is None:
        raise RuntimeError("Search service has not been configured")
    return _search_service


def _require_recommendation_service() -> RecommendationService:
    if _recommendation_service is None:
        raise RuntimeError("Recommendation service has not been configured")
    return _recommendation_service


def _require_assistant_service() -> AssistantService:
    if _assistant_service is None:
        raise RuntimeError("Assistant service has not been configured")
    return _assistant_service


def _require_media_service() -> MediaService:
    if _media_service is None:
        raise RuntimeError("Media service has not been configured")
    return _media_service


def _require_recognition_service() -> RecognitionService:
    if _recognition_service is None:
        raise RuntimeError("Recognition service has not been configured")
    return _recognition_service


def _require_charts_service() -> ChartsService:
    if _charts_service is None:
        raise RuntimeError("Charts service has not been configured")
    return _charts_service


def _require_new_releases_service() -> NewReleasesService:
    if _new_releases_service is None:
        raise RuntimeError("New releases service has not been configured")
    return _new_releases_service


@router.get("/")
def health_check():
    return _require_media_service().health_check()


@router.get("/latency_summary")
def latency_summary():
    return _require_media_service().latency_summary()


@router.get("/admin/catalog_coverage")
def catalog_coverage(include_fixtures: bool = True):
    fixtures = load_catalog_acceptance_fixtures() if include_fixtures else []
    return catalog_import_coverage_report(
        _require_server(),
        fixtures=fixtures,
    )


@router.post("/prepare_session")
def prepare_session(req: PrepareSessionRequest):
    if req.indexed_window:
        return prepare_playback_window(_require_server(), req.track_keys)
    return _require_media_service().prepare_session(req)


@router.post("/track_details")
def get_track_details(req: DownloadRequest):
    return _require_media_service().get_track_details(req)


@router.post("/related_tracks")
def get_related_tracks(req: RelatedTracksRequest, request: Request, background_tasks: BackgroundTasks):
    req.user_scope_id = account_scope(request, req.user_scope_id)
    return _require_media_service().get_related_tracks(req, defer=background_tasks.add_task)


@router.post("/familiar_tracks")
def get_familiar_tracks(
    req: FamiliarTracksRequest, request: Request, response: Response, background_tasks: BackgroundTasks,
):
    response.headers["Cache-Control"] = "no-store"
    scope = account_scope(request, req.user_scope_id)
    return familiar_tracks(_require_server(), req, scope, defer=background_tasks.add_task)


@router.get("/lyrics/{track_key}")
def get_track_lyrics(
    track_key: str,
    title: str = "",
    artist: str = "",
    album: str = "",
    duration: int | None = None,
    source_id: str = "",
    force_refresh: bool = False,
):
    return _require_media_service().get_track_lyrics(
        track_key,
        title=title,
        artist=artist,
        album=album,
        duration=duration,
        source_id=source_id,
        force_refresh=force_refresh,
    )


@router.post("/lyrics/{video_id}/meaning")
def get_track_lyrics_meaning(video_id: str, req: LyricsMeaningRequest, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    req.user_scope_id = assistant_scope(request, req.user_scope_id, stateless=True)
    with assistant_work(req.user_scope_id):
        return _require_media_service().get_track_lyrics_meaning(video_id, req)


@router.post("/search")
def search(req: SearchRequest, request: Request):
    req.user_scope_id = account_scope(request, req.user_scope_id)
    return _require_search_service().search(req)


@router.post("/recognize_audio")
async def recognize_audio(request: Request):
    return await _require_recognition_service().recognize_audio(request, resolve_scope=account_scope)


@router.get("/search_playlist/{playlist_id}")
def search_playlist(playlist_id: str):
    return _require_search_service().playlist_details(playlist_id)


@router.post("/recommended_artists")
def recommended_artists(req: SearchRequest, request: Request):
    req.user_scope_id = account_scope(request, req.user_scope_id)
    return _require_recommendation_service().recommended_artists(req)


@router.post("/suggest")
def get_suggestions(req: SearchRequest):
    return _require_search_service().suggest(req)


@router.get("/charts")
def charts(
    background_tasks: BackgroundTasks,
    request: Request,
    response: Response,
    country: str = "GLOBAL",
    range: str = "week",
    source: str = "all",
    limit: int = 60,
    include_history: bool = True,
    home_collections: bool = False,
):
    if source.strip().lower() == "tiktok":
        from ..charts.tiktok import personal_chart_enabled
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Authorization"
        if country.strip().upper() != "GLOBAL" or not personal_chart_enabled(account_scope(request, "guest")):
            return {"source": "tiktok", "country": country, "range": "day",
                    "entries": [], "status": "unavailable", "refreshing": False}
    if home_collections:
        return _require_charts_service().home_collections.get(country.upper())
    return _require_charts_service().get(
        country=country,
        range_key=range,
        source=source,
        limit=limit,
        include_history=include_history,
        defer=background_tasks.add_task,
    )


@router.get("/new_releases")
def new_releases(limit: int = 30, refresh: bool = False):
    return _require_new_releases_service().get(limit=limit, force=refresh, background=True)


@router.post("/recommend")
def recommend(req: SearchRequest, background_tasks: BackgroundTasks, request: Request):
    req.user_scope_id = account_scope(request, req.user_scope_id)
    return _require_recommendation_service().recommend(req, background_tasks=background_tasks)


@router.post("/interaction_event")
def recommendation_interaction_event(req: RecommendationInteractionEventRequest, request: Request):
    req.event_type = req.event_type.strip().lower()
    req.user_scope_id = account_scope(
        request, req.user_scope_id, allow_guest=req.event_type not in {"exclude_track", "exclude_artist"},
    )
    return _require_recommendation_service().interaction_event(req)


@router.post("/search_interaction")
def recommendation_search_interaction(req: RecommendationSearchEventRequest, request: Request):
    req.user_scope_id = account_scope(request, req.user_scope_id)
    return _require_recommendation_service().search_interaction(req)


@router.get("/recent_search_picks")
def recent_search_picks(request: Request, response: Response, user_scope_id: str = "guest", limit: int = 8):
    response.headers["Cache-Control"] = "no-store"
    return _require_recommendation_service().recent_search_picks(
        user_scope_id=account_scope(request, user_scope_id),
        limit=limit,
    )


@router.post("/history_seed")
def recommendation_history_seed(req: HistorySeedRequest, request: Request):
    import time
    req.user_scope_id = account_scope(
        request, req.user_scope_id, allow_guest=not req.pending_plays,
    )
    arrived = request.scope.get('neatie_history_received')
    route_wait_ms = round((time.perf_counter()-arrived)*1000,2) if arrived is not None else None
    result = _require_recommendation_service().history_seed(req)
    if isinstance(result,dict):
        result.setdefault('diagnostics',{})['history_route_wait_ms'] = route_wait_ms
    return result


@router.get("/recommendation/preferences")
def recommendation_preferences(request: Request, response: Response, user_scope_id: str = "guest"):
    response.headers["Cache-Control"] = "no-store"
    return _require_recommendation_service().recommendation_preferences(
        user_scope_id=account_scope(request, user_scope_id),
    )


@router.put("/recommendation/preferences")
def update_recommendation_preferences(req: RecommendationPreferencesRequest, request: Request):
    req.user_scope_id = account_scope(request, req.user_scope_id, allow_guest=False)
    return _require_recommendation_service().update_recommendation_preferences(req)


@router.get("/recommendation_model")
def recommendation_model_status():
    return _require_recommendation_service().model_status()


@router.get("/recommendation_model/versions")
def recommendation_model_versions():
    return _require_recommendation_service().model_versions()


@router.get("/model_registry/{model_key}/versions")
def model_registry_versions(model_key: str, limit: int = 20):
    return _require_recommendation_service().model_registry_versions(
        model_key=model_key,
        limit=limit,
    )


@router.post("/model_registry/{model_key}/activate")
def model_registry_activate(
    model_key: str,
    version: str,
    actor: str = "system",
    reason: str = "",
):
    return _require_recommendation_service().model_registry_activate(
        model_key=model_key,
        version=version,
        actor=actor,
        reason=reason,
    )


@router.post("/model_registry/{model_key}/rollback")
def model_registry_rollback(
    model_key: str,
    target_version: str = "",
    actor: str = "system",
    reason: str = "",
):
    return _require_recommendation_service().model_registry_rollback(
        model_key=model_key,
        target_version=target_version,
        actor=actor,
        reason=reason,
    )


@router.get("/model_registry/rollouts")
def model_registry_rollouts(model_key: str = "", limit: int = 50):
    return _require_recommendation_service().model_rollout_events(
        model_key=model_key,
        limit=limit,
    )


@router.get("/recommendation_experiments")
def recommendation_experiments(window_hours: int | None = None):
    server = _require_server()
    resolved_window_hours = int(
        window_hours or server.RECOMMENDATION_EXPERIMENT_EVAL_WINDOW_HOURS
    )
    return _require_recommendation_service().experiments(window_hours=resolved_window_hours)


@router.post("/recommendation_experiments/evaluate")
def recommendation_experiments_evaluate(
    force_promote: bool = False,
    window_hours: int | None = None,
):
    server = _require_server()
    resolved_window_hours = int(
        window_hours or server.RECOMMENDATION_EXPERIMENT_EVAL_WINDOW_HOURS
    )
    return _require_recommendation_service().evaluate_experiments(
        force_promote=force_promote,
        window_hours=resolved_window_hours,
    )


@router.post("/recommendation_model/train")
def recommendation_model_train(req: RecommendationModelTrainRequest):
    return _require_recommendation_service().train_model(req)


@router.get("/album/{album_id}")
def get_album_details(album_id: str):
    return _require_media_service().get_album_details(album_id)


@router.get("/artist/{artist_id}")
def get_artist_details(artist_id: str, background_tasks: BackgroundTasks,
                       view: str = "", section: str = "", collection_id: str = ""):
    service = _require_media_service()
    if not view and not section:
        return service.get_artist_details(artist_id)
    return service.get_artist_details(artist_id, overview=view == "overview",
                                      section=section, collection_id=collection_id,
                                      defer_persist=background_tasks.add_task)


@router.get("/artist_artwork/{token}")
def get_artist_artwork(token: str, size: int = 0):
    if size and size not in ARTWORK_SIZES:
        return Response(status_code=400)
    if size:
        from ..storage.artist_artwork import get_artist_artwork_cache
        cache = get_artist_artwork_cache(_require_server())
        cached = cache.read_variant(token, size) if cache is not None else None
    else:
        cached = read_artist_artwork(_require_server(), token)
    if cached is None:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    data, content_type = cached
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=2592000, immutable"},
    )


@router.get("/entity_artwork/{token}")
def get_entity_artwork(token: str, size: int = 0):
    if size and size not in ARTWORK_SIZES:
        return Response(status_code=400)
    if size:
        from ..storage.artist_artwork import get_entity_artwork_cache
        cache = get_entity_artwork_cache(_require_server())
        cached = cache.read_variant(token, size) if cache is not None else None
    else:
        cached = read_entity_artwork(_require_server(), token)
    if cached is None:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    data, content_type = cached
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=2592000, immutable"},
    )


@router.get("/assistant/sessions")
def assistant_list_sessions(request: Request, response: Response, user_scope_id: str = 'guest', include_archived: bool = False):
    response.headers['Cache-Control'] = 'no-store'
    user_scope_id = assistant_scope(request, user_scope_id)
    return _require_assistant_service().list_sessions(
        user_scope_id,
        include_archived=include_archived,
    )


@router.post("/assistant/sessions")
def assistant_create_session(req: AssistantSessionCreateRequest, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    req.user_scope_id = assistant_scope(request, req.user_scope_id)
    return _require_assistant_service().create_session(req)


@router.get("/assistant/sessions/{session_id}")
def assistant_get_session(session_id: str, request: Request, response: Response, user_scope_id: str = 'guest'):
    response.headers['Cache-Control'] = 'no-store'
    user_scope_id = assistant_scope(request, user_scope_id)
    return _require_assistant_service().get_session(session_id, user_scope_id)


@router.patch("/assistant/sessions/{session_id}")
def assistant_update_session(session_id: str, req: AssistantSessionUpdateRequest, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    req.user_scope_id = assistant_scope(request, req.user_scope_id)
    return _require_assistant_service().update_session(session_id, req)


@router.delete("/assistant/sessions/{session_id}")
def assistant_delete_session(session_id: str, request: Request, response: Response, user_scope_id: str = 'guest'):
    response.headers['Cache-Control'] = 'no-store'
    user_scope_id = assistant_scope(request, user_scope_id)
    return _require_assistant_service().delete_session(session_id, user_scope_id)


@router.post("/assistant/chat")
def assistant_chat(req: AssistantChatRequest, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    req.user_scope_id = assistant_scope(request, req.user_scope_id, stateless=req.song is not None)
    with assistant_work(req.user_scope_id):
        return _require_assistant_service().chat(req)


@router.post("/download")
def download_audio(req: DownloadRequest):
    return download_audio_runtime(_require_server(), req)


@router.get("/downloaded/{video_id}")
def stream_audio(video_id: str):
    return stream_audio_runtime(_require_server(), video_id)


@router.post("/playback/metrics")
def playback_metrics(metric: PlaybackMetric):
    record_playback_metric(metric)
    return {"ok": True}


@router.post("/playback/resolve")
def playback_resolve(req: PlaybackResolveRequest):
    return playback_resolve_runtime(
        _require_server(),
        req.track_key,
        title=req.title,
        artist=req.artist,
        album=req.album,
        duration=req.duration,
        source_id=req.source_id,
        source_provider=req.source_provider,
    )


@router.get("/playback/stream/{track_key}")
async def playback_stream(track_key: str, request: Request):
    return await dispatch_playback_stream(_require_server(), track_key, request)


@router.api_route("/playback/stream/window/{token}", methods=["GET", "HEAD"])
def playback_window(token: str, request: Request):
    return deliver_playback_window(_require_server(), token, request)


@router.get('/playback/diagnostics/{trace_id}')
def playback_diagnostics(trace_id: str, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return playback_delivery_report(trace_id)
