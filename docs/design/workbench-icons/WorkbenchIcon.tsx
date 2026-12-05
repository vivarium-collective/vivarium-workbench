import type { SVGProps } from "react";

export const icons = {
  "search": <><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></>,
  "investigate": <><circle cx="12" cy="4.5" r="2.5"/><path d="M12 7v4M5 15v-4h14v4"/><rect x="2" y="15" width="6" height="6" rx="1.6"/><rect x="16" y="15" width="6" height="6" rx="1.6"/></>,
  "resources": <><rect x="3" y="5" width="14" height="16" rx="2"/><path d="M7 2h12a2 2 0 0 1 2 2v13M7 10h6M7 14h6M7 17h3"/></>,
  "catalog": <><rect x="2" y="2" width="8.5" height="8.5" rx="1.8"/><rect x="13.5" y="2" width="8.5" height="8.5" rx="1.8"/><rect x="2" y="13.5" width="8.5" height="8.5" rx="1.8"/><rect x="13.5" y="13.5" width="8.5" height="8.5" rx="1.8"/><circle cx="6.25" cy="6.25" r="1.4"/><path d="M16 6.25h3.5M6.25 16v3.5"/><circle cx="17.75" cy="17.75" r="1.4"/></>,
  "process": <><rect x="8" y="6" width="8" height="12" rx="2"/><circle cx="3" cy="12" r="2"/><circle cx="21" cy="12" r="2"/><path d="M5 12h3m8 0h3"/></>,
  "runs-db": <><ellipse cx="12" cy="5" rx="8.5" ry="3"/><path d="M3.5 5v14a8.5 3 0 0 0 17 0V5M3.5 12a8.5 3 0 0 0 17 0"/></>,
  "explore": <><path d="M3 3v18h18M6 16l5-6 4 3 6-8"/><circle cx="11" cy="10" r="1.4" fill="currentColor" stroke="none"/><circle cx="15" cy="13" r="1.4" fill="currentColor" stroke="none"/></>,
  "studies": <><rect x="8.5" y="2" width="7" height="5" rx="1.5"/><path d="M12 7v4H5.5v4M12 11h6.5v4"/><rect x="1.5" y="15" width="8" height="7" rx="1.8"/><rect x="14.5" y="15" width="8" height="7" rx="1.8"/><path d="M4 19h3m10 0h3"/></>,
  "cycle": <><path d="M4.5 9a8 8 0 0 1 14-3L21 9m0-5v5h-5M19.5 15a8 8 0 0 1-14 3L3 15m0 5v-5h5"/><rect x="8.5" y="8.5" width="7" height="7" rx="1.8"/></>,
  "registry": <><circle cx="5" cy="5" r="2.5"/><rect x="2.5" y="9.5" width="5" height="5" rx="1.2"/><path d="M2.5 19h5M5 16.5v5M12 5h9m-9 7h9m-9 7h9"/></>,
  "chat": <><path d="M20 11a8 8 0 0 1-8 8H8l-5 3v-7a8 8 0 1 1 17-4Z"/><path d="M8 11h.01M12 11h.01M16 11h.01" strokeWidth="2.5"/></>,
  "code": <><path d="m8 6-6 6 6 6m8-12 6 6-6 6M14 4l-4 16"/></>,
  "settings": <><path d="m10 2-.8 3-2 .9-2.7-1.5-2 3.4 2.3 2.1v2.2l-2.3 2.1 2 3.4 2.7-1.5 2 .9.8 3h4l.8-3 2-.9 2.7 1.5 2-3.4-2.3-2.1V10l2.3-2.1-2-3.4-2.7 1.5-2-.9L14 2Z"/><circle cx="12" cy="11" r="3"/></>,
  "about": <><circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/></>,
  "composite": <><rect x="2" y="4" width="20" height="16" rx="3"/><rect x="9" y="8" width="6" height="8" rx="1.5"/><circle cx="5.5" cy="12" r="1.5"/><circle cx="18.5" cy="12" r="1.5"/><path d="M7 12h2m6 0h2"/></>,
} as const;
export type WorkbenchIconName = keyof typeof icons;
export function WorkbenchIcon({name, ...props}: SVGProps<SVGSVGElement> & {name: WorkbenchIconName}) {
  return <svg width={24} height={24} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.65} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{icons[name]}</svg>;
}
