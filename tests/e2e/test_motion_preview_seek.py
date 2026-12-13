"""Seeking during playback retains a paused frame after the surface redraws."""
from playwright.sync_api import expect

from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup


def test_seeking_a_playing_motion_preview_remains_paused(app):
    h = app
    page = h['page']
    nid = setup(h)
    preview = page.get_by_test_id('canvas-node-' + nid).locator('.motion-preview')
    expect(preview.locator('img')).to_be_visible(timeout=30000)
    preview.hover()
    expect(preview).to_have_attribute('data-motion-state', 'playing', timeout=30000)
    slider = preview.get_by_role('slider', name='播放进度', exact=True)
    slider.evaluate("e=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'45');e.dispatchEvent(new Event('input',{bubbles:true}))}")
    expect(preview).to_have_attribute('data-motion-state', 'paused')
    expect(preview.locator('canvas')).to_have_attribute('data-motion-frame', '45')
    # Each redraw notifies readiness. It must not revive the old play intent.
    page.wait_for_timeout(400)
    expect(preview).to_have_attribute('data-motion-state', 'paused')
    expect(preview.locator('canvas')).to_have_attribute('data-motion-frame', '45')
    assert not h['errors'], h['errors']
