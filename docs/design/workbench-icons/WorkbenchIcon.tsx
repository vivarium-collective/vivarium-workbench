import type { SVGProps } from "react";

export const icons = {
  "search": <><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></>,
  "investigate": <><rect x="7" y="2.5" width="5" height="5" rx="0.7"/><rect x="2.5" y="13" width="5" height="5" rx="0.7"/><path d="M9.5 7.5V10H5v3M9.5 10H15"/><circle cx="16" cy="15" r="4.3"/><path d="m19.1 18.1 3 3"/></>,
  "resources": <><rect x="3" y="5" width="14" height="16" rx="1.1"/><path d="M7 2h12a2 2 0 0 1 2 2v13M7 10h6M7 14h6M7 17h3"/></>,
  "catalog": <><rect x="2" y="2" width="8.5" height="8.5" rx="1.1"/><rect x="13.5" y="2" width="8.5" height="8.5" rx="1.1"/><rect x="2" y="13.5" width="8.5" height="8.5" rx="1.1"/><rect x="13.5" y="13.5" width="8.5" height="8.5" rx="1.1"/><circle cx="6.25" cy="6.25" r="1.4"/><path d="M16 6.25h3.5M6.25 16v3.5"/><circle cx="17.75" cy="17.75" r="1.4"/></>,
  "process": <><rect x="8" y="6" width="8" height="12" rx="1.1"/><circle cx="4" cy="12" r="2"/><circle cx="20" cy="12" r="2"/><path d="M6 12h2m8 0h2"/></>,
  "runs-db": <><ellipse cx="12" cy="5" rx="8.5" ry="3"/><path d="M3.5 5v14a8.5 3 0 0 0 17 0V5M3.5 12a8.5 3 0 0 0 17 0"/></>,
  "explore": <><path d="M3 3v18h18M6 12l5-5 4 2 6-6M8 18v-3M13 18v-4M18 18v-7"/></>,
  "studies": <><path d="M8 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><rect x="8" y="2" width="8" height="4" rx="1.1"/><path d="M8 10h8M8 14h4M8 18h4"/><path d="m15 17 1.5 1.5 2-3"/></>,
  "cycle": <><path d="M3.5 9a9 9 0 0 1 15.5-4L21 8m0-5v5h-5M20.5 15a9 9 0 0 1-15.5 4L3 16m0 5v-5h5"/><rect x="9" y="9" width="6" height="6" rx="0.7"/></>,
  "registry": <><circle cx="5" cy="5" r="2.5"/><rect x="2.5" y="9.5" width="5" height="5" rx="1.1"/><path d="M2.5 19h5M5 16.5v5M12 5h9m-9 7h9m-9 7h9"/></>,
  "chat": <><path d="M5 3.5h14A2 2 0 0 1 21 5.5v10a2 2 0 0 1-2 2H9L3 21V5.5a2 2 0 0 1 2-2Z"/><circle cx="7.5" cy="10.5" r=".7" fill="currentColor" stroke="none"/><circle cx="12" cy="10.5" r=".7" fill="currentColor" stroke="none"/><circle cx="16.5" cy="10.5" r=".7" fill="currentColor" stroke="none"/></>,
  "code": <><path d="m8 6-6 6 6 6m8-12 6 6-6 6M14 4l-4 16"/></>,
  "settings": <><path d="M9.5 2h5l.6 3 2 .9 2.6-1.5 2.5 4.3-2.4 2v2.6l2.4 2-2.5 4.3-2.6-1.5-2 .9-.6 3h-5l-.6-3-2-.9-2.6 1.5-2.5-4.3 2.4-2v-2.6l-2.4-2 2.5-4.3L7 5.9l2-.9Z"/><circle cx="12" cy="12" r="3.2"/></>,
  "about": <><circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/></>,
  "composite": <><rect x="2" y="4" width="20" height="16" rx="1.1"/><rect x="9" y="8" width="6" height="8" rx="1.1"/><circle cx="5.5" cy="12" r="1.5"/><circle cx="18.5" cy="12" r="1.5"/><path d="M7 12h2m6 0h2"/></>,
} as const;
export type WorkbenchIconName = keyof typeof icons;
export function WorkbenchIcon({name, ...props}: SVGProps<SVGSVGElement> & {name: WorkbenchIconName}) {
  return <svg width={24} height={24} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{icons[name]}</svg>;
}
