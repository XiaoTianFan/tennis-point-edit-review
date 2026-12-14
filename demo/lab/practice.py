"""Create a pair of synthetic sessions from the real helper and seed one lesson per session."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.coach_demo import build
from coach_record import load, save


def prepare(root):
    root.mkdir(parents=True)
    items = []
    for i in range(2):
        path = root / ('practice-' + str(i + 1))
        store = build(path, session=i)
        data = load(store, store.get())
        r = data['record']
        deep, short = 'P001-2', 'P003-2'
        first = r['shots'][0]['player']
        r['lessons'] = [dict(
            id='depth', player=first, title='Buy space on a deep return',
            observed='In the first drill the server backs up to take the third ball and misses long. '
                     'In the third, the return lands shorter and the server steps in.',
            interpretation='Less room at contact could make the third ball harder to control.',
            alternative='In this diagram the shots and outcomes are scripted. Try the pattern on court '
                        'with your own service targets.',
            practice='Alternate five deep and five shorter returns on the same line. Start recovering as the receiver turns.',
            test='For each depth, count third balls in play and balanced contacts. Change the recovery step in a second block.',
            shots=[deep, 'P001-3'], comparisons=[short, 'P003-3'],
            pair=dict(a=deep, b=short, watch='Follow the two bounces and compare the distance to the server’s third contact.'),
        )]
        save(store, r, data['revision'])
        items.append(dict(project=str(store.directory.resolve()), video=str((path / 'diagram.mp4').resolve()),
                          first=.4, credit='Synthetic drill created with Courtside. All events, names and positions are fictional.'))
    spec = root / 'studies.json'
    spec.write_text(json.dumps(dict(cleared=True, items=items), indent=2), encoding='utf8')
    print(spec)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    prepare(parser.parse_args().directory)
