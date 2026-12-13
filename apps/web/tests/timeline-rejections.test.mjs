import test from 'node:test';
import assert from 'node:assert/strict';
import {rejectedTimelineAddition} from '../src/client/timelineRejections.ts';
test('only definite timeline admission errors can be discarded automatically',()=>{
  const add={command:'timeline.edit',payload:{operation:{key:'add'}}};
  for(const code of ['SUBTITLE_TOO_LONG','SUBTITLE_LAYOUT_OVERFLOW','SUBTITLE_EMPTY','SUBTITLE_INVALID_TEXT','TIMELINE_SOURCE_UNAVAILABLE'])
    assert.equal(rejectedTimelineAddition(add,{outcome:'rejected',error:{code}}),true);
  for(const code of ['VERSION_CONFLICT','INPUT_CHANGED','NODE_LOCKED','NOT_FOUND','HOST_STOPPING'])
    assert.equal(rejectedTimelineAddition(add,{outcome:'rejected',error:{code}}),false);
  assert.equal(rejectedTimelineAddition(add,{outcome:'applied'}),false);
  assert.equal(rejectedTimelineAddition({command:'timeline.edit',payload:{operation:{key:'subtitle.edit'}}},{outcome:'rejected',error:{code:'SUBTITLE_TOO_LONG'}}),false);
  assert.equal(rejectedTimelineAddition({command:'reference.add',payload:{}},{outcome:'rejected',error:{code:'SUBTITLE_TOO_LONG'}}),false);
});
