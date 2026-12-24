/**
 * Base Component Class
 * Provides standardized lifecycle management, state subscriptions, and cleanup
 */

import { useStateSelector } from '@app/state/index.js';
import type { AppState } from '@app/state/index.js';

export interface BaseComponentConfig {
  className?: string;
  parentContainer?: HTMLElement;
  autoMount?: boolean;
}

export abstract class BaseComponent<TConfig extends BaseComponentConfig = BaseComponentConfig> {
  protected container: HTMLElement;
  protected config: Required<TConfig>;
  protected stateSubscriptions: (() => void)[] = [];
  protected eventListeners: Array<{
    element: HTMLElement | Document | Window;
    event: string;
    handler: EventListener;
    options?: boolean | AddEventListenerOptions;
  }> = [];
  protected mounted = false;
  protected destroyed = false;

  constructor(config: TConfig) {
    this.config = {
      className: '',
      parentContainer: undefined,
      autoMount: true,
      ...config
    } as Required<TConfig>;

    this.container = this.createContainer();

    if (this.config.autoMount && this.config.parentContainer) {
      this.mount(this.config.parentContainer);
    }
  }

  /**
   * Create the main container element
   * Override this method to customize container creation
   */
  protected createContainer(): HTMLElement {
    const container = document.createElement('div');
    if (this.config.className) {
      container.className = this.config.className;
    }
    return container;
  }

  /**
   * Mount the component to a parent container
   */
  public mount(parentContainer: HTMLElement): void {
    if (this.mounted || this.destroyed) {
      console.warn('Component already mounted or destroyed');
      return;
    }

    parentContainer.appendChild(this.container);
    this.mounted = true;
    this.onMount();
  }

  /**
   * Unmount the component from its parent
   */
  public unmount(): void {
    if (!this.mounted || this.destroyed) {

      return;
    }

    if (this.container.parentNode) {
      this.container.parentNode.removeChild(this.container);
    }

    this.mounted = false;
    this.onUnmount();
  }

  /**
   * Lifecycle hook called after mounting
   */
  protected onMount(): void {
    // Override in subclasses
  }

  /**
   * Lifecycle hook called after unmounting
   */
  protected onUnmount(): void {
    // Override in subclasses
  }

  /**
   * Get the component's root element
   */
  public getElement(): HTMLElement {
    return this.container;
  }

  /**
   * Check if component is currently mounted
   */
  public isMounted(): boolean {
    return this.mounted;
  }

  /**
   * Subscribe to state changes with automatic cleanup
   */
  protected subscribeToState<T>(
    selector: (state: AppState) => T,
    callback: (value: T) => void
  ): void {
    if (this.destroyed) {
      console.warn('Cannot subscribe to state on destroyed component');
      return;
    }

    const cleanup = useStateSelector(selector, callback);
    this.stateSubscriptions.push(cleanup);
  }

  /**
   * Add event listener with automatic cleanup
   */
  protected addEventListener<K extends keyof HTMLElementEventMap>(
    element: HTMLElement,
    event: K,
    handler: (this: HTMLElement, ev: HTMLElementEventMap[K]) => any,
    options?: boolean | AddEventListenerOptions
  ): void;
  protected addEventListener<K extends keyof DocumentEventMap>(
    element: Document,
    event: K,
    handler: (this: Document, ev: DocumentEventMap[K]) => any,
    options?: boolean | AddEventListenerOptions
  ): void;
  protected addEventListener<K extends keyof WindowEventMap>(
    element: Window,
    event: K,
    handler: (this: Window, ev: WindowEventMap[K]) => any,
    options?: boolean | AddEventListenerOptions
  ): void;
  protected addEventListener(
    element: HTMLElement | Document | Window,
    event: string,
    handler: EventListener,
    options?: boolean | AddEventListenerOptions
  ): void {
    if (this.destroyed) {
      console.warn('Cannot add event listener on destroyed component');
      return;
    }

    element.addEventListener(event, handler, options);
    this.eventListeners.push({
      element,
      event,
      handler,
      ...(options !== undefined && { options })
    });
  }

  /**
   * Remove a specific event listener
   */
  protected removeEventListener(
    element: HTMLElement | Document | Window,
    event: string,
    handler: EventListener,
    options?: boolean | AddEventListenerOptions
  ): void {
    element.removeEventListener(event, handler, options);

    const index = this.eventListeners.findIndex(
      listener => listener.element === element &&
                 listener.event === event &&
                 listener.handler === handler
    );

    if (index !== -1) {
      this.eventListeners.splice(index, 1);
    }
  }

  /**
   * Update component with new config
   * Override this method to handle config updates
   */
  public update(newConfig: Partial<TConfig>): void {
    if (this.destroyed) {
      console.warn('Cannot update destroyed component');
      return;
    }

    const oldConfig = { ...this.config };
    this.config = { ...this.config, ...newConfig };
    this.onUpdate(oldConfig, this.config);
  }

  /**
   * Lifecycle hook called when config is updated
   */
  protected onUpdate(_oldConfig: Required<TConfig>, _newConfig: Required<TConfig>): void {
    // Override in subclasses
  }

  /**
   * Show the component
   */
  public show(): void {
    this.container.style.display = '';
  }

  /**
   * Hide the component
   */
  public hide(): void {
    this.container.style.display = 'none';
  }

  /**
   * Toggle component visibility
   */
  public toggle(): void {
    if (this.container.style.display === 'none') {
      this.show();
    } else {
      this.hide();
    }
  }

  /**
   * Clean up all resources and destroy the component
   */
  public destroy(): void {
    if (this.destroyed) {
      return;
    }

    // Unmount if still mounted
    if (this.mounted) {
      this.unmount();
    }

    // Clean up state subscriptions
    this.stateSubscriptions.forEach(cleanup => cleanup());
    this.stateSubscriptions = [];

    // Clean up event listeners
    this.eventListeners.forEach(({ element, event, handler, options }) => {
      element.removeEventListener(event, handler, options);
    });
    this.eventListeners = [];

    // Call lifecycle hook
    this.onDestroy();

    this.destroyed = true;
  }

  /**
   * Lifecycle hook called when component is destroyed
   */
  protected onDestroy(): void {
    // Override in subclasses
  }

  /**
   * Check if component is destroyed
   */
  public isDestroyed(): boolean {
    return this.destroyed;
  }
}
