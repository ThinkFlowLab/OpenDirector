import schema from '@opendirector/contracts/schema';

export const audioSchemaKey='minimax.audio.parameters.v1';
// Names and stable IDs come from the shared contract, not an independent UI list.
export const audioVoiceOptions=schema.$defs.ModelsAudioParameters.properties.voice_id.oneOf.map(row=>({id:row.const,name:row.title}));
export const audioVoiceLabel=(id:unknown)=>audioVoiceOptions.find(row=>row.id===id)?.name??String(id??'未记录音色');
