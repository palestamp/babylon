/**
 * CSS Utilities
 * Helper functions for consistent styling and CSS class management
 */

/**
 * CSS class name builder with conditional logic
 */
export function cn(...classes: (string | undefined | null | false)[]): string {
  return classes.filter(Boolean).join(' ');
}

/**
 * CSS variable helpers
 */
export const CSS_VARS = {
  // Colors from timeline.css
  backgroundMain: 'var(--background-main)',
  textColor: 'var(--text-color)',
  gridLineColor: 'var(--grid-line-color)',
  majorGridLineColor: 'var(--major-grid-line-color)',
  minorGridLineColor: 'var(--minor-grid-line-color)',
  inputBorderColor: 'var(--input-border-color)',
} as const;

/**
 * Common component classes following BEM methodology
 */
export const COMPONENT_CLASSES = {
  // Base component classes
  component: 'hrd-component',
  componentContainer: 'hrd-component__container',
  componentContent: 'hrd-component__content',
  componentHeader: 'hrd-component__header',
  componentBody: 'hrd-component__body',
  componentFooter: 'hrd-component__footer',

  // State classes
  isVisible: 'hrd-is-visible',
  isHidden: 'hrd-is-hidden',
  isLoading: 'hrd-is-loading',
  isError: 'hrd-is-error',
  isSelected: 'hrd-is-selected',
  isDisabled: 'hrd-is-disabled',
  isActive: 'hrd-is-active',

  // Layout classes
  flex: 'hrd-flex',
  flexColumn: 'hrd-flex--column',
  flexRow: 'hrd-flex--row',
  flexCenter: 'hrd-flex--center',
  flexBetween: 'hrd-flex--between',
  flexWrap: 'hrd-flex--wrap',

  // Spacing classes
  gap1: 'hrd-gap--1',  // 4px
  gap2: 'hrd-gap--2',  // 8px
  gap3: 'hrd-gap--3',  // 12px
  gap4: 'hrd-gap--4',  // 16px

  padding1: 'hrd-p--1', // 4px
  padding2: 'hrd-p--2', // 8px
  padding3: 'hrd-p--3', // 12px
  padding4: 'hrd-p--4', // 16px

  margin1: 'hrd-m--1', // 4px
  margin2: 'hrd-m--2', // 8px
  margin3: 'hrd-m--3', // 12px
  margin4: 'hrd-m--4', // 16px

  // Typography classes
  textSmall: 'hrd-text--small',   // 12px
  textNormal: 'hrd-text--normal', // 14px
  textLarge: 'hrd-text--large',   // 16px

  fontWeight400: 'hrd-font-weight--400',
  fontWeight500: 'hrd-font-weight--500',
  fontWeight600: 'hrd-font-weight--600',

  // Interactive classes
  clickable: 'hrd-clickable',
  hoverable: 'hrd-hoverable',
  focusable: 'hrd-focusable',

  // Button classes
  btn: 'hrd-btn',
  btnPrimary: 'hrd-btn--primary',
  btnSecondary: 'hrd-btn--secondary',
  btnDanger: 'hrd-btn--danger',
  btnSmall: 'hrd-btn--small',
  btnLarge: 'hrd-btn--large',

  // Form classes
  formGroup: 'hrd-form-group',
  formLabel: 'hrd-form-label',
  formInput: 'hrd-form-input',
  formTextarea: 'hrd-form-textarea',
  formError: 'hrd-form-error',

  // List classes
  list: 'hrd-list',
  listItem: 'hrd-list__item',
  listItemContent: 'hrd-list__item-content',
  listItemActions: 'hrd-list__item-actions',

  // Modal classes
  modal: 'hrd-modal',
  modalBackdrop: 'hrd-modal__backdrop',
  modalContent: 'hrd-modal__content',
  modalHeader: 'hrd-modal__header',
  modalBody: 'hrd-modal__body',
  modalFooter: 'hrd-modal__footer',

  // Card classes
  card: 'hrd-card',
  cardHeader: 'hrd-card__header',
  cardBody: 'hrd-card__body',
  cardFooter: 'hrd-card__footer',
} as const;

/**
 * Create CSS styles object from properties
 */
export function createStyles(styles: Partial<CSSStyleDeclaration>): string {
  return Object.entries(styles)
    .filter(([_, value]) => value !== undefined && value !== null && value !== '')
    .map(([key, value]) => {
      // Convert camelCase to kebab-case
      const cssKey = key.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`);
      return `${cssKey}: ${value}`;
    })
    .join('; ');
}

/**
 * Theme color utilities
 */
export const THEME_COLORS = {
  primary: '#4a90e2',
  secondary: '#6c757d',
  success: '#28a745',
  danger: '#dc3545',
  warning: '#ffc107',
  info: '#17a2b8',

  // Grays
  gray100: '#f8f9fa',
  gray200: '#e9ecef',
  gray300: '#dee2e6',
  gray400: '#ced4da',
  gray500: '#adb5bd',
  gray600: '#6c757d',
  gray700: '#495057',
  gray800: '#343a40',
  gray900: '#212529',
} as const;

/**
 * Responsive breakpoint utilities
 */
export const BREAKPOINTS = {
  xs: '0px',
  sm: '576px',
  md: '768px',
  lg: '992px',
  xl: '1200px',
  xxl: '1400px',
} as const;

/**
 * Create media query string
 */
export function mediaQuery(breakpoint: keyof typeof BREAKPOINTS, type: 'min' | 'max' = 'min'): string {
  return `@media (${type}-width: ${BREAKPOINTS[breakpoint]})`;
}

/**
 * Animation utilities
 */
export const ANIMATIONS = {
  fadeIn: 'hrd-fade-in',
  fadeOut: 'hrd-fade-out',
  slideIn: 'hrd-slide-in',
  slideOut: 'hrd-slide-out',
  scaleIn: 'hrd-scale-in',
  scaleOut: 'hrd-scale-out',
} as const;

/**
 * Utility function to apply focus styles
 */
export function applyFocusStyles(element: HTMLElement): void {
  element.style.outline = 'none';
  element.style.boxShadow = '0 0 0 2px rgba(74, 144, 226, 0.5)';
}

/**
 * Utility function to remove focus styles
 */
export function removeFocusStyles(element: HTMLElement): void {
  element.style.outline = '';
  element.style.boxShadow = '';
}

/**
 * Create a CSS gradient
 */
export function linearGradient(direction: string, ...colors: string[]): string {
  return `linear-gradient(${direction}, ${colors.join(', ')})`;
}

/**
 * Create a CSS shadow
 */
export function boxShadow(options: {
  x?: number;
  y?: number;
  blur?: number;
  spread?: number;
  color?: string;
  inset?: boolean;
}): string {
  const { x = 0, y = 0, blur = 0, spread = 0, color = 'rgba(0, 0, 0, 0.1)', inset = false } = options;
  const insetStr = inset ? 'inset ' : '';
  return `${insetStr}${x}px ${y}px ${blur}px ${spread}px ${color}`;
}

/**
 * Create transition CSS
 */
export function transition(properties: string[], duration = '0.2s', timing = 'ease'): string {
  return properties.map(prop => `${prop} ${duration} ${timing}`).join(', ');
}

/**
 * Helper to toggle classes
 */
export function toggleClass(element: HTMLElement, className: string, condition?: boolean): boolean {
  if (condition !== undefined) {
    if (condition) {
      element.classList.add(className);
      return true;
    } else {
      element.classList.remove(className);
      return false;
    }
  }

  element.classList.toggle(className);
  return element.classList.contains(className);
}

/**
 * Helper to check if element has class
 */
export function hasClass(element: HTMLElement, className: string): boolean {
  return element.classList.contains(className);
}

/**
 * Helper to add multiple classes
 */
export function addClass(element: HTMLElement, ...classNames: string[]): void {
  element.classList.add(...classNames);
}

/**
 * Helper to remove multiple classes
 */
export function removeClass(element: HTMLElement, ...classNames: string[]): void {
  element.classList.remove(...classNames);
}
