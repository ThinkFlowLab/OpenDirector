import test from 'node:test';
import assert from 'node:assert/strict';
import {followScroll} from '../src/workbench/timelineViewport.ts';
test('playback pages before the right edge and leaves useful future time visible',()=>{
 assert.equal(followScroll(790,0,1000,4000),0);
 assert.equal(followScroll(800,0,1000,4000),550);
 assert.equal(followScroll(900,550,1000,4000),550);
});
test('explicit seeking reveals either side without paging an already visible position',()=>{
 assert.equal(followScroll(850,0,1000,4000,false),0);
 assert.equal(followScroll(1700,0,1000,4000,false),1450);
 assert.equal(followScroll(0,1450,1000,4000,false),0);
});
test('fit view and the end cannot scroll past content bounds',()=>{
 assert.equal(followScroll(1000,0,1000,0),0);
 assert.equal(followScroll(5000,3900,1000,4000),4000);
 assert.equal(followScroll(0,0,0,4000),0);
});
