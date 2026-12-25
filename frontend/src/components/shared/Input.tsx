import { forwardRef, useId, type InputHTMLAttributes } from 'react';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: string;
  error?: string;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, id, className = '', ...rest },
  ref,
) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(' ') || undefined;

  return (
    <div className="cs-field">
      <label htmlFor={inputId} className="cs-field__label">
        {label}
      </label>
      <input
        ref={ref}
        id={inputId}
        className={['cs-input', error ? 'cs-input--error' : '', className]
          .filter(Boolean)
          .join(' ')}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        {...rest}
      />
      {hint && !error && (
        <span id={hintId} className="cs-field__hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={errorId} className="cs-field__error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
});
