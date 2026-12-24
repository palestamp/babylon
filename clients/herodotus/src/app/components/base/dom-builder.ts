/**
 * DOM Builder Utilities
 * Typed element factory functions for safer and cleaner DOM manipulation
 */

export interface BaseElementProps {
  className?: string;
  id?: string;
  style?: Partial<CSSStyleDeclaration> | string;
  dataset?: Record<string, string>;
  attributes?: Record<string, string>;
  children?: (HTMLElement | string | number)[];
  textContent?: string;
  innerHTML?: string;
}

export interface InputElementProps extends BaseElementProps {
  type?: string;
  placeholder?: string;
  value?: string;
  name?: string;
  required?: boolean;
  disabled?: boolean;
  autocomplete?: string;
  checked?: boolean;
  disable_1_pass?: boolean;
  onChange?: (event: Event) => void;
}

export interface ButtonElementProps extends BaseElementProps {
  type?: 'button' | 'submit' | 'reset';
  disabled?: boolean;
  title?: string;
  onClick?: (event: MouseEvent) => void;
}

export interface FormElementProps extends BaseElementProps {
  onSubmit?: (event: SubmitEvent) => void;
  method?: string;
  action?: string;
}

export interface LabelElementProps extends BaseElementProps {
  htmlFor?: string;
}

export interface TextareaElementProps extends BaseElementProps {
  rows?: number;
  cols?: number;
  placeholder?: string;
  value?: string;
  name?: string;
  required?: boolean;
  disabled?: boolean;
}

/**
 * Apply common properties to an element
 */
function applyBaseProps(element: HTMLElement, props: BaseElementProps): void {
  if (props.className) {
    element.className = props.className;
  }

  if (props.id) {
    element.id = props.id;
  }

  if (props.style) {
    if (typeof props.style === 'string') {
      element.style.cssText = props.style;
    } else {
      Object.assign(element.style, props.style);
    }
  }

  if (props.dataset) {
    Object.entries(props.dataset).forEach(([key, value]) => {
      element.dataset[key] = value;
    });
  }

  if (props.attributes) {
    Object.entries(props.attributes).forEach(([key, value]) => {
      element.setAttribute(key, value);
    });
  }

  if (props.textContent !== undefined) {
    element.textContent = props.textContent;
  }

  if (props.innerHTML !== undefined) {
    element.innerHTML = props.innerHTML;
  }

  if (props.children) {
    props.children.forEach(child => {
      if (typeof child === 'string' || typeof child === 'number') {
        element.appendChild(document.createTextNode(String(child)));
      } else {
        element.appendChild(child);
      }
    });
  }
}

/**
 * Create a div element
 */
export function div(props: BaseElementProps = {}): HTMLDivElement {
  const element = document.createElement('div');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a span element
 */
export function span(props: BaseElementProps = {}): HTMLSpanElement {
  const element = document.createElement('span');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a paragraph element
 */
export function p(props: BaseElementProps = {}): HTMLParagraphElement {
  const element = document.createElement('p');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a heading element
 */
export function h1(props: BaseElementProps = {}): HTMLHeadingElement {
  const element = document.createElement('h1');
  applyBaseProps(element, props);
  return element;
}

export function h2(props: BaseElementProps = {}): HTMLHeadingElement {
  const element = document.createElement('h2');
  applyBaseProps(element, props);
  return element;
}

export function h3(props: BaseElementProps = {}): HTMLHeadingElement {
  const element = document.createElement('h3');
  applyBaseProps(element, props);
  return element;
}

export function h4(props: BaseElementProps = {}): HTMLHeadingElement {
  const element = document.createElement('h4');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a button element
 */
export function button(props: ButtonElementProps = {}): HTMLButtonElement {
  const element = document.createElement('button');

  if (props.type) {
    element.type = props.type;
  }

  if (props.disabled !== undefined) {
    element.disabled = props.disabled;
  }

  if (props.title) {
    element.title = props.title;
  }

  if (props.onClick) {
    element.addEventListener('click', props.onClick);
  }

  applyBaseProps(element, props);
  return element;
}

/**
 * Create an input element
 */
export function input(props: InputElementProps = {}): HTMLInputElement {
  const element = document.createElement('input');

  if (props.type) {
    element.type = props.type;
  }

  if (props.disable_1_pass) {
    element.setAttribute('data-1p-ignore', '');
  }

  if (props.placeholder) {
    element.placeholder = props.placeholder;
  }

  if (props.value !== undefined) {
    element.value = props.value;
  }

  if (props.name) {
    element.name = props.name;
  }

  if (props.required !== undefined) {
    element.required = props.required;
  }

  if (props.disabled !== undefined) {
    element.disabled = props.disabled;
  }

  if (props.autocomplete) {
    element.setAttribute('autocomplete', props.autocomplete);
  }

  if (props.checked !== undefined) {
    element.checked = props.checked;
  }

  if (props.onChange) {
    element.addEventListener('change', props.onChange);
  }

  applyBaseProps(element, props);
  return element;
}

/**
 * Create a textarea element
 */
export function textarea(props: TextareaElementProps = {}): HTMLTextAreaElement {
  const element = document.createElement('textarea');

  if (props.rows !== undefined) {
    element.rows = props.rows;
  }

  if (props.cols !== undefined) {
    element.cols = props.cols;
  }

  if (props.placeholder) {
    element.placeholder = props.placeholder;
  }

  if (props.value !== undefined) {
    element.value = props.value;
  }

  if (props.name) {
    element.name = props.name;
  }

  if (props.required !== undefined) {
    element.required = props.required;
  }

  if (props.disabled !== undefined) {
    element.disabled = props.disabled;
  }

  applyBaseProps(element, props);
  return element;
}

/**
 * Create a form element
 */
export function form(props: FormElementProps = {}): HTMLFormElement {
  const element = document.createElement('form');

  if (props.method) {
    element.method = props.method;
  }

  if (props.action) {
    element.action = props.action;
  }

  if (props.onSubmit) {
    element.addEventListener('submit', props.onSubmit);
  }

  applyBaseProps(element, props);
  return element;
}

/**
 * Create a label element
 */
export function label(props: LabelElementProps = {}): HTMLLabelElement {
  const element = document.createElement('label');

  if (props.htmlFor) {
    element.htmlFor = props.htmlFor;
  }

  applyBaseProps(element, props);
  return element;
}

/**
 * Create an unordered list element
 */
export function ul(props: BaseElementProps = {}): HTMLUListElement {
  const element = document.createElement('ul');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a list item element
 */
export function li(props: BaseElementProps = {}): HTMLLIElement {
  const element = document.createElement('li');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a horizontal rule element
 */
export function hr(props: BaseElementProps = {}): HTMLHRElement {
  const element = document.createElement('hr');
  applyBaseProps(element, props);
  return element;
}

/**
 * Create a small element
 */
export function small(props: BaseElementProps = {}): HTMLElement {
  const element = document.createElement('small');
  applyBaseProps(element, props);
  return element;
}

/**
 * Escape HTML to prevent XSS
 */
export function escapeHtml(text: string): string {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

/**
 * Template helper for safe HTML string interpolation
 */
export function html(strings: TemplateStringsArray, ...values: any[]): string {
  return strings.reduce((result, string, i) => {
    const value = values[i] ?? '';
    const escapedValue = typeof value === 'string' ? escapeHtml(value) : String(value);
    return result + string + escapedValue;
  }, '');
}

/**
 * Fragment helper for grouping elements without a wrapper
 */
export class DocumentFragment {
  private elements: HTMLElement[] = [];

  add(...elements: HTMLElement[]): this {
    this.elements.push(...elements);
    return this;
  }

  appendTo(parent: HTMLElement): void {
    this.elements.forEach(element => parent.appendChild(element));
  }

  getElements(): HTMLElement[] {
    return [...this.elements];
  }
}

/**
 * Create a document fragment
 */
export function fragment(...elements: HTMLElement[]): DocumentFragment {
  const frag = new DocumentFragment();
  return frag.add(...elements);
}
