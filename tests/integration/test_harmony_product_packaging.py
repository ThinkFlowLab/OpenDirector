"""Production payload exclusion must preserve wheel integrity and local edits."""
import base64
import csv
import hashlib
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from scripts.harmony.refresh_first_party import product_wheel
from scripts.harmony.create_stage01_project import create


def test_product_wheel_removes_only_selected_modules_and_repairs_record(tmp_path):
    path=tmp_path/'fixture.whl'
    with ZipFile(path,'w') as z:
        for name,data in {'example/core.py':b'production', 'example/stage.py':b'development',
                          'example-1.dist-info/METADATA':b'Name: example\nVersion: 1\n',
                          'example-1.dist-info/RECORD':b'obsolete'}.items():z.writestr(name,data)
    product_wheel(path,{'example/stage.py'})
    with ZipFile(path) as z:
        assert 'example/stage.py' not in z.namelist()
        assert z.read('example/core.py')==b'production'
        rows=list(csv.reader(StringIO(z.read('example-1.dist-info/RECORD').decode())))
        assert {row[0] for row in rows}==set(z.namelist())
        for name,digest,length in rows:
            if name.endswith('/RECORD'):assert digest==length=='';continue
            data=z.read(name)
            assert digest=='sha256='+base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
            assert int(length)==len(data)


def test_export_prunes_only_unmodified_previously_managed_stage_pages(tmp_path,monkeypatch):
    import scripts.harmony.create_stage01_project as exporter
    source=tmp_path/'source';source.mkdir()
    (source/'product.json').write_text(json.dumps(dict(exportExcludePrefixes=['raw/stage/'])))
    (source/'raw/stage').mkdir(parents=True);(source/'raw/stage/index.html').write_text('old stage')
    (source/'core.py').write_text('product')
    monkeypatch.setattr(exporter,'SOURCE',source)
    # Seed a prior managed export before the new exclusion takes effect.
    (source/'product.json').write_text(json.dumps(dict(exportExcludePrefixes=[])))
    dest=tmp_path/'destination';create(dest)
    (dest/'local-signing-config').write_text('must stay')
    (source/'product.json').write_text(json.dumps(dict(exportExcludePrefixes=['raw/stage/'])))
    (dest/'raw/stage/index.html').write_text('local user edit')
    with pytest.raises(ValueError,match='Local modification'):create(dest,update=True)
    assert (dest/'raw/stage/index.html').read_text()=='local user edit'
    (dest/'raw/stage/index.html').write_text('old stage')
    result=create(dest,update=True)
    assert result['removedFiles']==1 and not (dest/'raw/stage/index.html').exists()
    assert (dest/'local-signing-config').read_text()=='must stay'
