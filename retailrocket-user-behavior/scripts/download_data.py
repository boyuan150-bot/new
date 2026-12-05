"""Download RetailRocket events.csv from a pinned public mirror; save provenance."""
from pathlib import Path
import hashlib
import json
import shutil
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://huggingface.co/datasets/DanielKiani/RetailRocket-Recommender-Data/resolve/8fd99d33aec35ddce7cbcf5f94d9e51f644be5ca/data/RetailRocket-Recommender-Data/data/events.csv'
EXPECTED_SNAPSHOT_SHA256 = '3745aa83238b1e6d44d8fda209807899f420084398f94ddf745f3cbcfecbf9e7'

def main():
    raw = ROOT / 'data/raw'
    raw.mkdir(parents=True, exist_ok=True)
    dest = raw / 'events.csv'
    if not dest.exists():
        download = raw / 'events.download'
        req = urllib.request.Request(URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=60) as response, download.open('wb') as out:
            shutil.copyfileobj(response, out)
        if zipfile.is_zipfile(download):
            with zipfile.ZipFile(download) as archive:
                names = [name for name in archive.namelist() if Path(name).name == 'events.csv']
                if len(names) != 1:
                    raise ValueError('Expected exactly one events.csv in source archive')
                with archive.open(names[0]) as source, dest.open('wb') as out:
                    shutil.copyfileobj(source, out)
        else:
            with download.open('rb') as source:
                if not source.read(150).startswith(b'timestamp,visitorid,event,itemid,transactionid'):
                    raise ValueError('Unexpected response; not the source event CSV')
            shutil.copyfile(download, dest)
        download.unlink()
    with dest.open('rb') as source:
        if not source.readline().strip().startswith(b'timestamp,visitorid,event,itemid,transactionid'):
            raise ValueError('Unexpected CSV header')
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if digest != EXPECTED_SNAPSHOT_SHA256:
        raise ValueError('File differs from the verified project snapshot; do not silently reuse results')
    (raw / 'provenance.json').write_text(json.dumps({
        'dataset': 'RetailRocket recommender system dataset',
        'publisher': 'Retail Rocket', 'download_url': URL,
        'retrieval_note': 'Public Hugging Face mirror pinned to a revision; original Kaggle API returned HTTP 404 in this environment.',
        'source_page': 'https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset',
        'sha256': digest, 'bytes': dest.stat().st_size,
        'checksum_note': 'Computed on downloaded bytes for reproducibility; not a publisher-signed checksum.'
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'bytes': dest.stat().st_size, 'sha256': digest}))

if __name__ == '__main__':
    main()
