export type ErrorBody = {
  error: string;
  message: string;
  kind?:
    | "upstream_down"
    | "not_found"
    | "partial_data"
    | "unauthorized"
    | "forbidden"
    | "conflict"
    | "payload_too_large"
    | "rate_limited"
    | "validation_error";
};

export class BffError extends Error {
  readonly status: number;
  readonly body: ErrorBody;

  constructor(status: number, body: ErrorBody) {
    super(body.message);
    this.status = status;
    this.body = body;
  }
}