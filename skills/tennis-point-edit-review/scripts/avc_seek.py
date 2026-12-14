"""Check AVC entry points without decoding frames. Optional index-only working copy."""
import shutil
from pathlib import Path


def sync_samples(source, lines, length):
    """Compare container sync flags with AVC IDR units in those samples.

    The demuxer must run with +noparse+nofillin. Elementary stream parsing can
    promote recovery points to keyframes even if the MP4 index excludes them.
    """
    if length not in (1, 2, 4):
        raise ValueError('Unknown AVC length format. Use the media command.')
    marked, closed, pts = [], [], []
    with source.open('rb') as stream:
        for index, line in enumerate(lines, 1):
            fields = dict(item.split('=', 1) for item in line.split('|') if '=' in item)
            if not fields.get('pts', '').isdigit():
                raise ValueError('Direct playback needs nonnegative timestamps. Use the media command.')
            pts.append(int(fields['pts']))
            if 'K' not in fields.get('flags', ''):
                continue
            marked.append(index)
            pos, size = int(fields['pos']), int(fields['size'])
            if pos < 0 or size <= 0:
                raise ValueError('Missing AVC sample position. Use the media command.')
            stream.seek(pos)
            while size > 0:
                head = stream.read(length+1)
                n = int.from_bytes(head[:length], 'big')
                if len(head) != length+1 or n < 1 or length+n > size:
                    raise ValueError('Inconsistent AVC samples. Use the media command.')
                if head[-1] & 31 == 5:
                    closed.append(index)
                    break
                stream.seek(n-1, 1)
                size -= length+n
    if not closed or closed[0] != 1:
        raise ValueError('Direct playback needs an initial IDR picture. Use the media command.')
    return pts, marked, closed


def _find(f, start, end, path):
    while start+8 <= end:
        f.seek(start)
        head = f.read(8)
        size, name = int.from_bytes(head[:4], 'big'), head[4:]
        offset = 8
        if size == 1:
            size, offset = int.from_bytes(f.read(8), 'big'), 16
        elif size == 0:
            size = end-start
        if not offset <= size <= end-start:
            raise ValueError('Invalid MP4 box size. Use the media command.')
        if name == path[0]:
            if len(path) == 1:
                yield start, size
            else:
                yield from _find(f, start+offset, start+size, path[1:])
        start += size


def indexed_copy(source, target, marked, closed):
    """Remove open-GOP recovery points from a NEW review copy only.

    Limit to a single exact, full stss table. Shrink it in place with a free
    box so no chunk offset, sample byte or timestamp has to be rewritten.
    """
    if not target:
        raise ValueError('MP4 index includes non-IDR recovery points. Supply --seek-copy NEW.mp4 '
                         'for an index-only review copy or use the media command.')
    target = Path(target).resolve()
    if target.exists() or target.suffix.lower() != '.mp4':
        raise ValueError('Choose a new MP4 path for the index-only copy')

    def word(n):
        return n.to_bytes(4, 'big')

    def table(samples):
        return word(16+4*len(samples))+b'stss'+word(0)+word(len(samples))+b''.join(map(word,samples))

    old, new = table(marked), table(closed)
    spare = len(old)-len(new)
    with source.open('rb') as f:
        boxes = _find(f, 0, source.stat().st_size, b'moov/trak/mdia/minf/stbl/stss'.split(b'/'))
        matches = []
        for offset, size in boxes:
            if size == len(old):
                f.seek(offset)
                if f.read(size) == old:
                    matches.append(offset)
        if len(matches) != 1 or spare < 8:
            raise ValueError('Cannot safely shorten the MP4 sync index. Use the media command.')
        offset = matches[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as out:
            f.seek(0)
            left = offset
            while left:
                block = f.read(min(left, 2**20))
                if not block:
                    raise ValueError('Source changed during copy')
                out.write(block)
                left -= len(block)
            out.write(new+word(spare)+b'free'+bytes(spare-8))
            f.seek(offset+len(old))
            shutil.copyfileobj(f, out, 2**20)
    return target
