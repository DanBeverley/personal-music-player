"""Lossless AAC chunk indexing for the single-track files produced by FFmpeg.

AVFoundation reads an MP4 chunk as a unit. FFmpeg's audio-only remux can group
about 1 MiB (a minute of AAC) into one chunk. Change only stsc/stco, retaining
every sample, timestamp, edit and encoded byte. Unsupported layouts fail closed.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

_CONTAINERS = {b'moov', b'trak', b'mdia', b'minf', b'stbl'}
_MAX_INDEX = 8 * 1024 * 1024


@dataclass(frozen=True)
class IndexedAacWindow:
    header: bytes
    # Each range belongs to the correspondingly ordered, pinned input object.
    ranges: tuple[tuple[int, int], ...]
    boundaries: tuple[float, ...]


def _indexed_media(prefix: bytes, size: int):
    """Read the fast-start index without fetching any encoded AAC samples."""
    offset, ftyp, moov = 0, None, None
    while offset + 8 <= len(prefix):
        length, kind = struct.unpack_from('>I4s', prefix, offset)
        if length < 8 or offset + length > size:
            raise ValueError('Invalid cached MP4 extent')
        if kind == b'mdat':
            if not ftyp or not moov or offset + length != size:
                raise ValueError('Expected a fast-start MP4 with one media body')
            return ftyp, moov, offset + 8, length - 8
        if offset + length > len(prefix):
            break
        if kind == b'ftyp' and ftyp is None:
            ftyp = prefix[offset:offset + length]
        elif kind == b'moov' and moov is None:
            moov = prefix[offset + 8:offset + length]
        elif kind != b'free':
            raise ValueError('Unsupported cached MP4 layout')
        offset += length
    raise ValueError('Cached MP4 index does not fit in the prefix')


def _audio_specific_config(description: bytes) -> bytes:
    """Extract the decoder config, independent of a recording's bitrate."""
    if description[:8] != b'\0\0\0\0\0\0\0\1':
        raise ValueError('Expected one MP4 sample entry')
    (kind, entry), = _atoms(description[8:])
    if kind != b'mp4a' or len(entry) < 28 or entry[8:10] != b'\0\0':
        raise ValueError('Expected an AAC audio sample entry')
    descriptors = [body for kind, body in _atoms(entry[28:]) if kind == b'esds']
    if len(descriptors) != 1:
        raise ValueError('Expected one AAC descriptor')

    def descriptor(data, tag):
        if len(data) < 2 or data[0] != tag:
            raise ValueError('Missing AAC descriptor')
        length = 0
        for i in range(1, min(len(data), 5)):
            length = (length << 7) | (data[i] & 127)
            if data[i] < 128:
                if i + 1 + length <= len(data):
                    return data[i + 1:i + 1 + length]
                break
        raise ValueError('Invalid AAC descriptor length')

    es = descriptor(descriptors[0][4:], 3)
    if len(es) < 3 or es[2] & 224:
        raise ValueError('Unsupported AAC descriptor flags')
    decoder = descriptor(es[3:], 4)
    if len(decoder) < 13 or decoder[0] != 0x40:
        raise ValueError('Unsupported AAC object type')
    config = descriptor(decoder[13:], 5)
    if len(config) < 2 or config[0] >> 3 != 2:
        raise ValueError('Expected AAC-LC audio')
    return entry[16:28] + config


def build_indexed_aac_window(inputs: list[tuple[bytes, int]]) -> IndexedAacWindow:
    """Build an immutable MP4 index over compatible, already rechunked AAC."""
    if not 2 <= len(inputs) <= 4 or sum(length for _, length in inputs) > 32 * 1024**2:
        raise ValueError('Audio window exceeds the assembly budget')
    template, signature, media_scale, movie_scale = None, None, 0, 0
    sizes, deltas, groups, ranges, boundaries = [], [], [], [], [0.0]
    sample_bytes = total_ticks = 0
    chunk_starts = []
    for prefix, length in inputs:
        ftyp, moov, start, media_size = _indexed_media(prefix, length)
        boxes = {}

        def inspect(data):
            for kind, body in _atoms(data):
                if kind in _CONTAINERS or kind == b'edts':
                    if kind in boxes:
                        raise ValueError('Expected one prepared audio track')
                    boxes[kind] = body
                    inspect(body)
                elif kind in {b'mvhd', b'tkhd', b'mdhd', b'hdlr', b'elst',
                              b'stsd', b'stsz', b'stts', b'stsc', b'stco', b'co64'}:
                    if kind in boxes:
                        raise ValueError('Duplicate MP4 table')
                    boxes[kind] = body

        inspect(moov)
        if boxes.get(b'hdlr', b'')[8:12] != b'soun':
            raise ValueError('Expected one audio stream')
        if any(len(boxes.get(k, b'')) < 24 or boxes[k][0] != 0
               for k in (b'mvhd', b'tkhd', b'mdhd')):
            raise ValueError('Unsupported MP4 durations')
        scale = struct.unpack_from('>I', boxes[b'mdhd'], 12)[0]
        source_movie_scale = struct.unpack_from('>I', boxes[b'mvhd'], 12)[0]
        config = _audio_specific_config(boxes.get(b'stsd', b''))
        if scale not in {44100, 48000} or not source_movie_scale:
            raise ValueError('Unsupported AAC timescale')
        if template is None:
            template, signature = (ftyp, moov), config
            media_scale, movie_scale = scale, source_movie_scale
        if scale != media_scale or config != signature:
            raise ValueError('Incompatible AAC recordings')

        def table(kind, layout):
            body = boxes.get(kind, b'')
            width = struct.calcsize(layout)
            if len(body) < 8 or body[:4] != bytes(4):
                raise ValueError('Invalid cached MP4 table')
            count = struct.unpack_from('>I', body, 4)[0]
            if not count or len(body) != 8 + count * width:
                raise ValueError('Invalid cached MP4 table size')
            return list(struct.iter_unpack(layout, body[8:]))

        sample_table = boxes.get(b'stsz', b'')
        if len(sample_table) < 12 or sample_table[:4] != bytes(4):
            raise ValueError('Invalid AAC sample sizes')
        fixed, count = struct.unpack_from('>II', sample_table, 4)
        if not 0 < count <= 70_000 or len(sample_table) != 12 + (0 if fixed else count * 4):
            raise ValueError('AAC sample count exceeds the window budget')
        track_sizes = [fixed] * count if fixed else list(struct.unpack_from(f'>{count}I', sample_table, 12))
        if not all(track_sizes) or sum(track_sizes) != media_size:
            raise ValueError('AAC media bytes do not match the sample table')
        track_deltas = []
        for n, duration in table(b'stts', '>II'):
            if not n or not 0 < duration <= 1024 or len(track_deltas) + n > count:
                raise ValueError('Invalid AAC sample duration')
            track_deltas.extend([duration] * n)
        if len(track_deltas) != count:
            raise ValueError('AAC sample duration count mismatch')

        # Retain the packet containing a fractional edit. Shorten its index
        # interval to preserve the edit's timing without re-encoding AAC.
        first_sample, last_sample, elapsed = 0, count, 0
        if b'elst' in boxes:
            (edit_duration, media_time, rate), = table(b'elst', '>IiI')
            if rate != 65536 or not 0 <= media_time <= 4096 or not edit_duration:
                raise ValueError('Unsupported AAC edit')
            while first_sample < count and elapsed + track_deltas[first_sample] <= media_time:
                elapsed += track_deltas[first_sample]
                first_sample += 1
            if first_sample == count:
                raise ValueError('AAC edit removed every sample')
            track_deltas[first_sample] -= media_time - elapsed
            duration_limit = (edit_duration * scale + source_movie_scale - 1) // source_movie_scale
            present_ticks = sum(track_deltas[first_sample:])
            if abs(present_ticks - duration_limit) > 4096:
                raise ValueError('AAC edit trims more than encoder padding')
            while last_sample > first_sample and present_ticks - track_deltas[last_sample - 1] >= duration_limit:
                last_sample -= 1
                present_ticks -= track_deltas[last_sample]
            if last_sample == first_sample:
                raise ValueError('AAC edit removed every sample')
            track_deltas[last_sample - 1] -= max(0, present_ticks - duration_limit)

        offsets = table(b'co64', '>Q') if b'co64' in boxes else table(b'stco', '>I')
        mapping = table(b'stsc', '>III')
        if (mapping[0][0] != 1 or any(not n or desc != 1 or i > len(offsets)
                                    for i, n, desc in mapping)
                or any(a[0] >= b[0] for a, b in zip(mapping, mapping[1:]))):
            raise ValueError('Invalid AAC chunk mapping')
        cursor, byte_offset, entry = 0, start, 0
        for chunk, (offset,) in enumerate(offsets, 1):
            if entry + 1 < len(mapping) and mapping[entry + 1][0] == chunk:
                entry += 1
            n = mapping[entry][1]
            if offset != byte_offset or cursor + n > count:
                raise ValueError('AAC chunks are not contiguous')
            byte_offset += sum(track_sizes[cursor:cursor + n])
            cursor += n
        if cursor != count:
            raise ValueError('AAC chunk count mismatch')

        media_start = start + sum(track_sizes[:first_sample])
        ranges.append((media_start, start + media_size - sum(track_sizes[last_sample:]) - 1))
        ticks, n = 0, 0
        for sample_size, duration in zip(track_sizes[first_sample:last_sample],
                                         track_deltas[first_sample:last_sample]):
            if n and ticks + duration > media_scale:
                groups.append(n)
                n = ticks = 0
            if not n:
                chunk_starts.append(sample_bytes)
            n += 1
            ticks += duration
            sample_bytes += sample_size
            sizes.append(sample_size)
            deltas.append(duration)
            total_ticks += duration
        groups.append(n)
        boundaries.append(total_ticks / media_scale)

    def pack_table(layout, entries):
        return bytes(4) + struct.pack('>I', len(entries)) + b''.join(
            struct.pack(layout, *entry) for entry in entries)

    timing = [(sum(1 for _ in run), delta) for delta, run in groupby(deltas)]
    mapping = [(i, n, 1) for i, n in enumerate(groups, 1) if i == 1 or n != groups[i - 2]]
    replacements = {
        b'stts': pack_table('>II', timing),
        b'stsc': pack_table('>III', mapping),
        b'stsz': bytes(8) + struct.pack(f'>{len(sizes) + 1}I', len(sizes), *sizes),
    }
    movie_ticks = (total_ticks * movie_scale + media_scale - 1) // media_scale
    durations = {b'mvhd': (16, movie_ticks), b'tkhd': (20, movie_ticks), b'mdhd': (16, total_ticks)}

    def rewrite(data, payload_offset):
        result = []
        for kind, body in _atoms(data):
            if kind in {b'edts', b'sgpd', b'sbgp', b'udta'}:
                continue
            if kind in durations:
                i, value = durations[kind]
                body = body[:i] + struct.pack('>I', value) + body[i + 4:]
            elif kind in replacements:
                body = replacements[kind]
            elif kind in {b'stco', b'co64'}:
                kind = b'stco'
                body = pack_table('>I', [(payload_offset + start,) for start in chunk_starts])
            elif kind in _CONTAINERS:
                body = rewrite(body, payload_offset)
            result.append(_box(kind, body))
        return b''.join(result)

    ftyp, moov = template
    payload_offset = len(ftyp) + 16 + len(rewrite(moov, 0))
    header = ftyp + _box(b'moov', rewrite(moov, payload_offset)) + struct.pack('>I4s', sample_bytes + 8, b'mdat')
    return IndexedAacWindow(header, tuple(ranges), tuple(boundaries))


def _atoms(data):
    offset = 0
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError('mp4_atom_truncated')
        size, kind = struct.unpack_from('>I4s', data, offset)
        header = 8
        if size == 1:
            if offset + 16 > len(data):
                raise ValueError('mp4_atom_truncated')
            size = struct.unpack_from('>Q', data, offset + 8)[0]
            header = 16
        if size < header or offset + size > len(data):
            raise ValueError('mp4_atom_bounds')
        yield kind, data[offset + header:offset + size]
        offset += size


def _box(kind, data):
    return struct.pack('>I4s', len(data) + 8, kind) + data


def aac_startup_extent(data: bytes, total: int, *, limit: int = 262144):
    """Return (required bytes, index complete) for two indexed AAC chunks.

    Only inspect a bounded prefix. An incomplete/unsupported/oversized index
    never proves readiness; callers may still serve the valid stored file.
    """
    offset = 0
    try:
        while offset + 8 <= len(data):
            size, kind = struct.unpack_from('>I4s', data, offset)
            header = 8
            if size == 1:
                if offset + 16 > len(data):
                    return min(offset + 16, limit, total), False
                size, header = struct.unpack_from('>Q', data, offset + 8)[0], 16
            if size < header or offset + size > total:
                return len(data), False
            if kind == b'moov':
                end = offset + size
                if end > limit:
                    return min(limit, total), False
                if end > len(data):
                    return end, False
                offsets = []
                def inspect(payload):
                    for box, body in _atoms(payload):
                        if box in _CONTAINERS:
                            inspect(body)
                        elif box in {b'stco', b'co64'}:
                            width, fmt = (4, 'I') if box == b'stco' else (8, 'Q')
                            if len(body) < 8:
                                raise ValueError('mp4_offsets_invalid')
                            count = struct.unpack_from('>I', body, 4)[0]
                            if not count or len(body) != 8 + count * width or offsets:
                                raise ValueError('mp4_offsets_invalid')
                            offsets.extend(struct.unpack_from('>' + fmt, body, 8 + i * width)[0]
                                           for i in range(min(count, 3)))
                            if count <= 2:
                                offsets.append(total)
                inspect(data[offset + header:end])
                if not offsets or offsets[0] < end or any(a >= b for a, b in zip(offsets, offsets[1:])):
                    return len(data), False
                required = offsets[min(2, len(offsets) - 1)]
                return min(required, limit, total), required <= limit and required <= total
            if kind not in {b'ftyp', b'free'}:
                return len(data), False
            offset += size
        return min(offset + 8, limit, total), False
    except (ValueError, struct.error, RecursionError):
        return len(data), False


def rechunk_aac(path: str) -> bool:
    """Reindex a fast-start, contiguous AAC file in place, outside live reads.

    Memory is bounded by the index, not the audio body. A false result denotes
    another audio codec; malformed/fragmented/encrypted layouts are rejected.
    The caller still performs its normal complete decode/duration validation.
    """
    size = os.path.getsize(path)
    top, moov, mdat = [], None, None
    with open(path, 'rb') as source:
        offset = 0
        while offset < size:
            header = source.read(8)
            if len(header) != 8:
                raise ValueError('mp4_header_truncated')
            length, kind = struct.unpack('>I4s', header)
            header_size = 8
            if length == 1:
                extended = source.read(8)
                if len(extended) != 8:
                    raise ValueError('mp4_header_truncated')
                length, header_size = struct.unpack('>Q', extended)[0], 16
            if length == 0:
                length = size - offset
            if length < header_size or offset + length > size:
                raise ValueError('mp4_header_bounds')
            if kind not in {b'ftyp', b'free', b'moov', b'mdat'}:
                raise ValueError('mp4_layout_unsupported')
            if kind == b'moov':
                if moov is not None or length > _MAX_INDEX:
                    raise ValueError('mp4_index_bounds')
                moov = source.read(length - header_size)
            if kind == b'mdat':
                if mdat is not None:
                    raise ValueError('mp4_multiple_media_bodies')
                mdat = (offset + header_size, length - header_size)
            top.append((offset, length, kind))
            offset += length
            source.seek(offset)
    if moov is None or mdat is None:
        raise ValueError('mp4_index_missing')
    tables, tracks = {}, 0

    def inspect(data):
        nonlocal tracks
        for kind, payload in _atoms(data):
            if kind == b'trak':
                tracks += 1
            if kind in {b'mvex', b'saio', b'senc', b'sinf'}:
                raise ValueError('mp4_layout_unsupported')
            if kind in {b'mdhd', b'hdlr', b'stsd', b'stsz', b'stts', b'stsc', b'stco', b'co64'}:
                if kind in tables:
                    raise ValueError('mp4_duplicate_table')
                tables[kind] = payload
            if kind in _CONTAINERS:
                inspect(payload)

    inspect(moov)
    if tracks != 1 or tables.get(b'hdlr', b'')[8:12] != b'soun':
        raise ValueError('mp4_single_audio_required')
    description = tables.get(b'stsd', b'')
    if len(description) < 16 or struct.unpack_from('>I', description, 4)[0] != 1:
        raise ValueError('mp4_description_invalid')
    if description[12:16] != b'mp4a':
        return False

    def table(kind, width):
        payload = tables.get(kind, b'')
        if len(payload) < 8 or payload[:4] != b'\0' * 4:
            raise ValueError('mp4_table_invalid')
        count = struct.unpack_from('>I', payload, 4)[0]
        if not count or len(payload) != 8 + count * width:
            raise ValueError('mp4_table_bounds')
        return payload, count

    mdhd = tables.get(b'mdhd', b'')
    position = 12 if mdhd[:1] == b'\0' else 20 if mdhd[:1] == b'\1' else -1
    if position < 0 or len(mdhd) < position + 4:
        raise ValueError('mp4_timescale_invalid')
    timescale = struct.unpack_from('>I', mdhd, position)[0]
    sizes = tables.get(b'stsz', b'')
    if len(sizes) < 12:
        raise ValueError('mp4_sample_sizes_invalid')
    constant, count = struct.unpack_from('>II', sizes, 4)
    if not 0 < count <= 500_000 or len(sizes) != 12 + (0 if constant else count * 4):
        raise ValueError('mp4_sample_sizes_invalid')
    sample_sizes = [constant] * count if constant else list(struct.unpack_from(f'>{count}I', sizes, 12))
    if not timescale or not all(sample_sizes) or sum(sample_sizes) != mdat[1]:
        raise ValueError('mp4_media_size_invalid')
    timing, timing_count = table(b'stts', 8)
    durations = []
    for i in range(timing_count):
        samples, delta = struct.unpack_from('>II', timing, 8 + i * 8)
        if not samples or not delta or len(durations) + samples > count:
            raise ValueError('mp4_sample_timing_invalid')
        durations.extend([delta] * samples)
    if len(durations) != count:
        raise ValueError('mp4_sample_timing_invalid')
    offset_kind = b'co64' if b'co64' in tables else b'stco'
    if b'co64' in tables and b'stco' in tables:
        raise ValueError('mp4_offset_tables_conflict')
    offsets_table, chunk_count = table(offset_kind, 8 if offset_kind == b'co64' else 4)
    fmt = 'Q' if offset_kind == b'co64' else 'I'
    offsets = struct.unpack_from(f'>{chunk_count}{fmt}', offsets_table, 8)
    mapping, mapping_count = table(b'stsc', 12)
    entries = [struct.unpack_from('>III', mapping, 8 + i * 12) for i in range(mapping_count)]
    if (entries[0][0] != 1 or any(not n or description != 1 or first > chunk_count
            for first, n, description in entries) or any(a[0] >= b[0] for a, b in zip(entries, entries[1:]))):
        raise ValueError('mp4_chunk_mapping_invalid')
    index, sample, byte_offset = 0, 0, mdat[0]
    for chunk, offset in enumerate(offsets, 1):
        if index + 1 < len(entries) and entries[index + 1][0] == chunk:
            index += 1
        n = entries[index][1]
        if offset != byte_offset or sample + n > count:
            raise ValueError('mp4_noncontiguous_chunks')
        byte_offset += sum(sample_sizes[sample:sample + n])
        sample += n
    if sample != count:
        raise ValueError('mp4_chunk_mapping_invalid')

    groups, starts, ticks, n, byte_offset = [], [], 0, 0, 0
    for sample_size, delta in zip(sample_sizes, durations):
        if n and ticks + delta > timescale:
            groups.append(n)
            ticks, n = 0, 0
        if not n:
            starts.append(byte_offset)
        ticks, n, byte_offset = ticks + delta, n + 1, byte_offset + sample_size
    groups.append(n)
    entries = [(i, n, 1) for i, n in enumerate(groups, 1) if i == 1 or n != groups[i - 2]]
    mapping = b'\0' * 4 + struct.pack('>I', len(entries)) + b''.join(struct.pack('>III', *e) for e in entries)

    def rewrite(data, shift):
        result = []
        for kind, payload in _atoms(data):
            if kind == b'stsc':
                payload = mapping
            elif kind == offset_kind:
                payload = b'\0' * 4 + struct.pack('>I', len(starts)) + b''.join(
                    struct.pack('>' + fmt, mdat[0] + shift + offset) for offset in starts)
            elif kind in _CONTAINERS:
                payload = rewrite(payload, shift)
            result.append(_box(kind, payload))
        return b''.join(result)

    moov_entry = next(item for item in top if item[2] == b'moov')
    if moov_entry[0] >= mdat[0]:
        raise ValueError('mp4_faststart_required')
    initial = _box(b'moov', rewrite(moov, 0))
    replacement = _box(b'moov', rewrite(moov, len(initial) - moov_entry[1]))
    if len(replacement) > _MAX_INDEX:
        raise ValueError('mp4_index_bounds')
    target = Path(path + '.rechunk')
    created = False
    try:
        with open(path, 'rb') as source, target.open('xb') as output:
            created = True
            for offset, length, kind in top:
                if kind == b'moov':
                    output.write(replacement)
                    continue
                source.seek(offset)
                remaining = length
                while remaining:
                    block = source.read(min(remaining, 65536))
                    if not block:
                        raise ValueError('mp4_body_truncated')
                    output.write(block)
                    remaining -= len(block)
        if target.stat().st_size != size + len(replacement) - moov_entry[1]:
            raise ValueError('mp4_output_size_invalid')
        os.replace(target, path)
        return True
    finally:
        if created:
            target.unlink(missing_ok=True)


def _replay_description(moov):
    for step in (b'trak', b'mdia', b'minf', b'stbl', b'stsd'):
        moov, = [body for kind, body in _atoms(moov) if kind == step]
    return moov


def check_replay_header(prefix):
    # A successful FFmpeg decode alone does not guarantee a browser can
    # initialize the AAC decoder. Require the actual AudioSpecificConfig.
    boxes = _atoms(prefix)
    for kind, body in boxes:
        if kind == b'moov':
            return _audio_specific_config(_replay_description(body))
    raise ValueError('Missing replay header')


def _legacy_movie(movie):
    """Repair only the known single-track FFmpeg empty AAC-LC descriptor."""
    desc = _replay_description(movie)
    (kind, entry), = _atoms(desc[8:])
    if kind != b'mp4a' or len(entry) < 28:
        raise ValueError('Unexpected replay codec')
    channels = int.from_bytes(entry[16:18], 'big')
    rate = int.from_bytes(entry[24:26], 'big')
    if channels != 2 or rate not in (44100, 48000):
        raise ValueError('Unsupported legacy AAC layout')
    config = b'\x12\x10' if rate == 44100 else b'\x11\x90'

    def patch(data):
        out = []
        for tag, value in _atoms(data):
            if tag in _CONTAINERS:
                value = patch(value)
            elif tag == b'stsd':
                value = value[:8] + patch(value[8:])
            elif tag == b'mp4a':
                value = value[:28] + patch(value[28:])
            elif tag == b'esds':
                # Match the old FFmpeg header exactly except for bitrate fields.
                prefix = bytes.fromhex('00000000 038080801b 000100 048080800d 4015000000')
                if (len(value) != 36 or not value.startswith(prefix)
                        or value[30:] != bytes.fromhex('068080800102')):
                    raise ValueError('Unknown legacy AAC descriptor')
                value = (value[:8] + bytes([value[8]+7]) + value[9:16] +
                         bytes([value[16]+7]) + value[17:30] +
                         bytes.fromhex('0580808002') + config + value[30:])
            out.append(_box(tag, value))
        return b''.join(out)

    return patch(movie)


def restore_fragmented_replay(data, directory, duration):
    """Use a private session file. Never change the original replay or its TTL."""
    import tempfile
    from .stream_cache import validate_capture_file

    boxes = _atoms(data)
    ftyp, brand = next(boxes)
    tag, movie = next(boxes, (None, None))
    if ftyp != b'ftyp' or tag != b'moov' or b'mvex' not in movie:
        raise ValueError('Unexpected replay layout')
    try:
        _audio_specific_config(_replay_description(movie))
    except ValueError:
        # Captures use relative moof offsets. Only the movie header grows.
        start = len(brand) + 8
        data = data[:start] + _box(tag, _legacy_movie(movie)) + data[start+8+len(movie):]
        check_replay_header(data)
    with tempfile.NamedTemporaryFile(dir=directory, suffix='.mp4', delete=False) as raw:
        path = Path(raw.name)
    try:
        path.write_bytes(data)
        flat = Path(validate_capture_file(str(path), duration, 'audio/mp4'))
        return flat, flat.stat().st_size, duration
    finally:
        path.unlink(missing_ok=True)
