import type {ComponentProps} from 'react';
import {TimelinePlayer as ActualTimelinePlayer} from '../../../../apps/web/src/workbench/TimelinePlayer';
import {PreviewMedia as ActualPreviewMedia} from '../../../../apps/web/src/workbench/PreviewMedia';
import type {TimelinePlaybackEvidence,TimelineResourceEvidence,PreviewResourceEvidence} from './playbackEvidence';
export {PlaybackContext,PreviewCoordinator} from '../../../../apps/web/src/workbench/PreviewMedia';
export type {TimelinePlayerHandle} from '../../../../apps/web/src/workbench/TimelinePlayer';
export type {TimelinePlaybackEvidence,TimelineResourceEvidence,PreviewResourceEvidence} from './playbackEvidence';
export const TimelinePlayer=ActualTimelinePlayer as (props:ComponentProps<typeof ActualTimelinePlayer>&{onDiagnostics?:(value:TimelinePlaybackEvidence)=>void;onResources?:(value:TimelineResourceEvidence)=>void})=>ReturnType<typeof ActualTimelinePlayer>;
export const PreviewMedia=ActualPreviewMedia as (props:ComponentProps<typeof ActualPreviewMedia>&{onResources?:(value:PreviewResourceEvidence)=>void})=>ReturnType<typeof ActualPreviewMedia>;
