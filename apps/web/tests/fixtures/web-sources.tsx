import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server.edge';
import type {AssistantToolCall} from '@opendirector/contracts';
import {WebSources,webSources} from '../../src/workbench/WebSources';
export function render(calls:AssistantToolCall[]){return renderToStaticMarkup(<WebSources calls={calls}/>)}
export {webSources};
