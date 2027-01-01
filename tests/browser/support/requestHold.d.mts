export interface HeldRoute<Request> {
  request(): Request;
  fallback(): Promise<void>;
  continue(): Promise<void>;
}

export type RequestRouteHandler<Request> = (route: HeldRoute<Request>) => Promise<void>;

export interface RequestHoldContext<Request> {
  route(pattern: string | RegExp, handler: RequestRouteHandler<Request>): Promise<void>;
}

export function installRequestHold<Request>(
  context: RequestHoldContext<Request>,
  pattern: string | RegExp,
): Promise<(matches: (request: Request) => boolean) => {
  started: Promise<void>;
  release(): void;
}>;
