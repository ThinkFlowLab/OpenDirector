"""An image's visual sequence must not guess its canonically sorted AssetRef."""
import base64,json
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from PIL import Image
import pytest

from opendirector_backend.modules.models.text_generation import messages
from opendirector_backend.modules.motion.generation_contract import configuration


def context(motion=True):
    rows=[];files={}
    # Reference order is deliberately opposite to canonical resource UUID order.
    for key,title,size,color in [('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb','真实画布',(640,360),'red'),
                                ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','真实时间线',(960,540),'blue')]:
        output=BytesIO();Image.new('RGB',size,color).save(output,format='PNG');raw=output.getvalue()
        asset=dict(assetId=key,kind='image',fingerprint='sha256:'+sha256(raw).hexdigest())
        metadata=dict(width=size[0],height=size[1],mimeType='image/png',sizeBytes=len(raw))
        row=dict(referenceId=key,role='reference',asset=asset,metadata=metadata,sourceTrace=dict(title=title));rows.append(row);files[key]=(raw,metadata)
    config=dict(spec=dict(promptParts=[dict(type='text',text='展示实际界面')]))
    if motion:config['motionGeneration']=configuration({},working_document=dict(id='cccccccc-cccc-4ccc-8ccc-cccccccccccc',revision=1),font_fingerprint='sha256:'+'a'*64,resources=[v['asset'] for v in rows])
    opened=[]
    def open_content(_pid,key):
        raw,metadata=files[key];handle=BytesIO(raw);opened.append(key)
        return SimpleNamespace(handle=handle,metadata=metadata,fingerprint='sha256:'+sha256(raw).hexdigest(),close=handle.close)
    return SimpleNamespace(snapshot=dict(configuration=config,resolvedInputs=rows),project_id='project',
        coordinator=SimpleNamespace(publication=SimpleNamespace(open_content=open_content)),check_stop=lambda:None),files,opened


@pytest.mark.parametrize('include_media',[True,False])
def test_motion_pairs_each_reference_title_with_its_own_identity_and_dimensions(include_media):
    ctx,files,opened=context();rows=ctx.snapshot['resolvedInputs']
    assert ctx.snapshot['configuration']['motionGeneration']['resources']==[rows[1]['asset'],rows[0]['asset']]
    parts=messages(ctx,include_media=include_media)[0]['content']
    for index,row in enumerate(rows):
        at=1+index*(2 if include_media else 1);label=parts[at]['text']
        assert f'【参考{index+1}：{row["sourceTrace"]["title"]}】' in label
        assert json.dumps(dict(asset=row['asset'],dimensions={k:row['metadata'][k] for k in ['width','height']}),ensure_ascii=False,sort_keys=True,separators=(',',':')) in label
        assert rows[1-index]['asset']['assetId'] not in label
        if include_media:assert base64.b64decode(parts[at+1]['image_url']['url'].split(',',1)[1])==files[row['asset']['assetId']][0]
    assert opened==([v['asset']['assetId'] for v in rows] if include_media else [])


def test_ordinary_text_reference_labels_are_unchanged():
    ctx,_,_=context(motion=False);parts=messages(ctx)[0]['content']
    assert parts[1]==dict(type='text',text='【参考1：真实画布】')
    assert parts[3]==dict(type='text',text='【参考2：真实时间线】')


def test_binding_text_is_identical_after_snapshot_key_order_changes():
    ctx,_,_=context();first=messages(ctx)
    ctx.snapshot=json.loads(json.dumps(ctx.snapshot,sort_keys=True))
    assert messages(ctx)==first
    first=messages(ctx,include_media=False)
    ctx.snapshot=json.loads(json.dumps(ctx.snapshot))
    assert messages(ctx,include_media=False)==first
