---
applyTo: "frontend/**"
---

# Specific instructions for frontend development.

## ⛔ CSS Location — Non-Negotiable Rules

**ALL CSS must live in `frontend/src/styles/`. No exceptions.**

> All CSS lives in `frontend/src/styles/` and is loaded only through `frontend/src/app.css`, which holds a header comment and the `@import` list, in a fixed order, and nothing else. `app.css` is the one stylesheet the application loads, imported in `frontend/src/routes/+layout.svelte`. Components hold none. A new component's scoped section goes in the part for its area, and a part that would pass 1,000 lines is split at a rule boundary into a new file added to the list at the same place in the order.

### FORBIDDEN patterns — never do these:

```svelte
<!-- ❌ NEVER: <style> blocks inside .svelte files -->
<style>
  .my-button { color: red; }
</style>
```

```svelte
<!-- ❌ NEVER: inline style attributes -->
<div style="color: red; margin: 8px;">...</div>
<button style="background: blue;">...</button>
```

```ts
// ❌ NEVER: style strings in TypeScript/JavaScript
element.style.color = 'red';
const styles = { color: 'red' };
```

```svelte
<!-- ❌ NEVER: style directives -->
<div style:color="red">...</div>
```

### CORRECT pattern — always do this:

Add a named class to the part in `frontend/src/styles/` for its area, then apply it in the template:

```css
/* frontend/src/styles/<part>.css */
.my-button {
  color: var(--accent-primary);
  margin: var(--spacing-sm);
}
```

```svelte
<!-- frontend/src/lib/components/MyComponent.svelte -->
<button class="my-button">Click me</button>
```

### Dynamic state is the only exception

Only JS-driven dynamic values that cannot be expressed as toggled CSS classes may use a style binding, and only with a CSS variable:

```svelte
<!-- ✅ ALLOWED only when value is truly dynamic -->
<div style="--progress: {percent}%">...</div>
```

```css
/* The visual rule still lives in frontend/src/styles/ */
.progress-bar::after { width: var(--progress); }
```

---

## CSS Variables

All colors, spacing, and typography values are defined as CSS variables in `frontend/src/styles/foundations.css`. **Always use variables — never hard-code values.**

| Variable | Purpose |
|---|---|
| `--bg-color` | Page background (#ffffff) |
| `--bg-gray` | Secondary background (#f2f2f2) |
| `--text-color` | Body text (#757575) |
| `--text-dark` | Heading/emphasis text (#000000) |
| `--text-muted` | Muted/disabled text (#858585) |
| `--accent-primary` | Brand blue (rgba(41,98,255,0.8)) |
| `--accent-hover` | Hover accent (#f18e00) |
| `--accent-link` | Link color (#F2784B) |
| `--footer-bg` | Footer background (#003660) |
| `--footer-text` | Footer text (#ffffff) |
| `--spacing-sm` | 0.5rem |
| `--spacing-md` | 1rem |
| `--spacing-lg` | 1.5rem |
| `--spacing-xl` | 2rem |
| `--spacing-xxl` | 3rem |

When you need a new reusable value, **add it as a CSS variable in `:root`** in `frontend/src/styles/foundations.css` before using it.

---

## CSS Organization in `frontend/src/styles/`

Follow these section headers when adding new rules:

```css
/* ==================== */
/* Component Name       */
/* ==================== */
```

Group styles by component or feature. Keep existing sections intact. Do not scatter related rules.

### Rules for one component's own elements

A component's own rules go in a section of the part in `frontend/src/styles/` for its area (`components-*.css`, `routes-dashboard-*.css`, `routes-live-preview-*.css`), in path order, headed with the component's path, scoped by a class named for that path: `s-` and the path under `src/` in kebab case, without `lib/components/` and route groups (`lib/components/UsbCopyDialog.svelte` → `s-usb-copy-dialog`, `routes/(dashboard)/dashboard/queue/+page.svelte` → `s-routes-dashboard-queue-page`). Every element in the component's template carries that class, and every selector in the section names it (`.row.s-usb-copy-dialog`), so its selectors match no other component's elements. An element that a child component draws is styled through a scoped ancestor (`.panel.s-usb-copy-dialog .btn`).

---

## Project Specific Guidelines

- The default screen is a **7-inch display**. All styles must be optimized for 800×480 and 1024×600 resolutions first, then scale up for larger screens.
- Use relative units (`rem`, `%`, `vh`/`vw`) over fixed `px` wherever possible.
- Test layout at both 800×480 and 1024×600 before considering work done.

---

## Svelte Component Rules

- `.svelte` files contain **only** `<script>`, template markup, and **no** `<style>` blocks. `frontend/src/lib/no-style-blocks.test.ts` fails on any `<style>` block.
- Apply styling exclusively through CSS classes defined in `frontend/src/styles/`.
- Use `class:` directive for conditional classes (not `style:`):

```svelte
<!-- ✅ CORRECT: toggle a class -->
<div class:active={isActive} class="panel">...</div>

<!-- ❌ WRONG: toggle a style -->
<div style:background={isActive ? 'blue' : 'gray'}>...</div>
```

---

## Building

- The project is built on Docker. IDE errors on some library imports are due to VSCode not resolving dependencies installed inside the container — these are not real errors.
- The backend runs **natively** (not in Docker). See the root `copilot-instructions.md` for details.
