# Workbench icon system

Standalone SVGs and a React/TypeScript component. All icons use a 24 x 24 viewBox, 1.65 stroke, rounded caps and joins, and currentColor.

```tsx
import { WorkbenchIcon } from './WorkbenchIcon';
<WorkbenchIcon name="process" width={24} height={24} className="nav-icon" />
```

Set color through CSS (e.g. #647184 inactive, #2446b5 active). For SVGs loaded through img tags, currentColor does not inherit from the parent; inline them or use the React component. Keep accessible navigation labels. Composite is an optional additional icon. The reference sheet displays enlarged and 24 px versions. These are design assets, not a tested integration into the existing workbench.
