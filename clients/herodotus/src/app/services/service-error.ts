/**
 * Error thrown by every service. Its message is ready to show to the user;
 * the original error is available as `cause`.
 */
export class ServiceError extends Error {
  constructor(message: string, cause: unknown) {
    super(cause instanceof Error ? `${message}: ${cause.message}` : message, { cause });
    this.name = 'ServiceError';
  }
}
