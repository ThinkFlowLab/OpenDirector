"""Canvas overview geometry; parameters are published with the node sizing policy."""

def overview_height(data, subtitles, layout):
    rows = ([layout['visualHeight']] if data['visualTrack']['clips'] else [])
    if data['motionTrack']['clips']:rows.append(layout['audioHeight'])
    rows += [layout['audioHeight']] * len(data['audioTracks'])
    if any(s['data']['cues'] for s in subtitles):rows.append(layout['subtitleHeight'])
    tracks = sum(rows) + max(0, len(rows)-1)*layout['rowGap']
    return (2*(layout['padding']+layout['borderWidth']) + layout['toolbarHeight'] + layout['toolbarGap']
            + layout['rulerHeight'] + layout['rulerGap'] + max(layout['minimumRowsHeight'], tracks))
