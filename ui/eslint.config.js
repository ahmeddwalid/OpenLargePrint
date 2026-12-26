// Accessibility lint for the interface (A11Y-001..005). Type and style
// checking stay with tsc; this config only parses TypeScript and applies
// eslint-plugin-jsx-a11y's recommended rules.
import jsxA11y from 'eslint-plugin-jsx-a11y';
import tseslint from 'typescript-eslint';

const a11y = jsxA11y.flatConfigs.recommended;

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  {
    ...a11y,
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: { ...a11y.languageOptions, parser: tseslint.parser },
    rules: {
      ...a11y.rules,
      // Option rows put their text two spans below the label.
      'jsx-a11y/label-has-associated-control': ['error', { depth: 3 }],
      // The Reader's scrolling text takes focus so the keyboard can scroll it.
      'jsx-a11y/no-noninteractive-tabindex': ['error', { tags: ['main'] }],
    },
  },
];
