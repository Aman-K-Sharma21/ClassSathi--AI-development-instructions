type Listener = (event: Event) => void;

class FakeUploadTarget {
  private readonly listeners = new Map<string, Listener[]>();

  addEventListener(type: string, listener: Listener) {
    const current = this.listeners.get(type) ?? [];
    current.push(listener);
    this.listeners.set(type, current);
  }

  emit(type: string, event: Event) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }
}

export class FakeXMLHttpRequest {
  static instances: FakeXMLHttpRequest[] = [];

  static reset() {
    FakeXMLHttpRequest.instances = [];
  }

  readonly upload = new FakeUploadTarget();
  readonly headers: Record<string, string> = {};
  readonly responseHeaders: Record<string, string> = {};
  private readonly listeners = new Map<string, Listener[]>();

  method = '';
  url = '';
  async = true;
  body: FormData | null = null;
  status = 0;
  statusText = '';
  responseText = '';
  aborted = false;

  constructor() {
    FakeXMLHttpRequest.instances.push(this);
  }

  open(method: string, url: string, async = true) {
    this.method = method;
    this.url = url;
    this.async = async;
  }

  setRequestHeader(name: string, value: string) {
    this.headers[name.toLowerCase()] = value;
  }

  getResponseHeader(name: string): string | null {
    return this.responseHeaders[name.toLowerCase()] ?? null;
  }

  addEventListener(type: string, listener: Listener) {
    const current = this.listeners.get(type) ?? [];
    current.push(listener);
    this.listeners.set(type, current);
  }

  send(body: FormData) {
    this.body = body;
  }

  abort() {
    this.aborted = true;
    this.emit('abort', new Event('abort'));
  }

  private emit(type: string, event: Event) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }

  emitProgress(loaded: number, total: number, lengthComputable = true) {
    this.upload.emit(
      'progress',
      Object.assign(new Event('progress'), {
        loaded,
        total,
        lengthComputable,
      }),
    );
  }

  respond(
    status: number,
    payload?: unknown,
    options: { statusText?: string; retryAfter?: string } = {},
  ) {
    this.status = status;
    this.statusText = options.statusText ?? '';

    if (payload !== undefined) {
      this.responseText =
        typeof payload === 'string' ? payload : JSON.stringify(payload);
      this.responseHeaders['content-type'] = 'application/json';
    }

    if (options.retryAfter) {
      this.responseHeaders['retry-after'] = options.retryAfter;
    }

    this.emit('load', new Event('load'));
  }

  emitError() {
    this.status = 0;
    this.emit('error', new Event('error'));
  }
}
