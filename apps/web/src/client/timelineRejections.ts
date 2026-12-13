import type {CommandsCommand,CommandsReceipt} from '@opendirector/contracts';

// These are definite admission failures, not lost receipts or stale edit baselines.
const admissionErrors=new Set(['SUBTITLE_EMPTY','SUBTITLE_INVALID_TEXT','SUBTITLE_TOO_LONG','SUBTITLE_LAYOUT_OVERFLOW',
  'TIMELINE_SOURCE_KIND','TIMELINE_SOURCE_UNAVAILABLE','TIMELINE_OUTPUT_UNSUPPORTED','TIMELINE_TOO_SHORT',
  'MEDIA_DURATION_MISSING','SOURCE_OUT_OF_BOUNDS','MOTION_SOURCE_OUT_OF_BOUNDS',
  'MOTION_TRACK_OVERLAP','AUDIO_TRACK_OVERLAP','INVALID_SUBTITLE_INTERVAL',
  'ASSET_DELETED','ASSET_NOT_FOUND','ASSET_FILE_MISSING','ASSET_FILE_CORRUPT']);
export function rejectedTimelineAddition(command:CommandsCommand,receipt:CommandsReceipt){
  const adding=command.command==='timeline.edit'&&['add','add_asset'].includes(command.payload.operation.key)||
    command.command==='node.create_connected'&&command.payload.kind==='timeline'&&command.payload.direction==='downstream';
  return adding&&receipt.outcome==='rejected'&&admissionErrors.has(receipt.error?.code??'');
}
