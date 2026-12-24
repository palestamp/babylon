import { dispatch, Actions } from '@app/state/index.js';

/**
 * Run an operation the user started and report how it goes.
 * Errors are shown as a toast and rethrown, so callers can keep a form open or revert a control.
 */
export async function withToasts<T>(
  operation: () => Promise<T>,
  messages: { pending?: string; success?: string } = {}
): Promise<T> {
  if (messages.pending) dispatch(Actions.showInfoToast(messages.pending));
  try {
    const result = await operation();
    if (messages.success) dispatch(Actions.showSuccessToast(messages.success));
    return result;
  } catch (error) {
    dispatch(Actions.showErrorToast(error instanceof Error ? error.message : 'Something went wrong'));
    throw error;
  }
}
