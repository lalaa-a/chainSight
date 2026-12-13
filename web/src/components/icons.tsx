import type { ReactNode, SVGProps } from "react";

type IconProps = Omit<SVGProps<SVGSVGElement>, "children"> & { size?: number };

function icon(paths: ReactNode) {
  return function Icon({ size = 16, className, ...rest }: IconProps) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.6}
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
        focusable="false"
        className={className}
        {...rest}
      >
        {paths}
      </svg>
    );
  };
}

export const IconCheck = icon(<path d="M3.5 8.5l3 3 6-7" />);
export const IconX = icon(<path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />);
export const IconAlert = icon(
  <>
    <path d="M8 2.2l6.2 11.3H1.8z" />
    <path d="M8 6.6v3.1M8 11.7v.05" />
  </>,
);
export const IconHelp = icon(
  <>
    <circle cx="8" cy="8" r="6" />
    <path d="M6.3 6.4a1.8 1.8 0 1 1 2.5 1.6c-.5.2-.8.6-.8 1.1M8 11.3v.05" />
  </>,
);
export const IconInfo = icon(
  <>
    <circle cx="8" cy="8" r="6" />
    <path d="M8 7.1v4M8 4.9v.05" />
  </>,
);
export const IconFlag = icon(<path d="M3.5 14V2.5M3.5 3h8l-1.7 2.8 1.7 2.7h-8" />);
export const IconKey = icon(
  <>
    <circle cx="5.3" cy="10.7" r="2.8" />
    <path d="M7.3 8.7L13 3M11 5l1.6 1.6" />
  </>,
);
export const IconSwap = icon(<path d="M2.5 5.5h10.5L10.5 3M13.5 10.5H3L5.5 13" />);
export const IconForward = icon(<path d="M2.5 8h10M9 4.5L12.5 8 9 11.5" />);
export const IconUsers = icon(
  <>
    <circle cx="6" cy="5.5" r="2.2" />
    <path d="M2 13.2c.4-2.2 2-3.6 4-3.6s3.6 1.4 4 3.6" />
    <circle cx="11.6" cy="6" r="1.8" />
    <path d="M11.4 9.6c1.5 0 2.5 1.1 2.7 2.7" />
  </>,
);
export const IconCopy = icon(
  <>
    <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
    <path d="M3.5 10.5H3a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1h6.5a1 1 0 0 1 1 1v.5" />
  </>,
);
export const IconDownload = icon(<path d="M8 2.5v8M4.5 7L8 10.5 11.5 7M3 13.5h10" />);
export const IconTrash = icon(
  <>
    <path d="M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.6 8.2h5.8l.6-8.2M6.5 7v3.5M9.5 7v3.5" />
  </>,
);
export const IconLink = icon(
  <path d="M6.5 9.5l3-3M7 4.6l1-1a2.8 2.8 0 0 1 4 4l-1 1M9 11.4l-1 1a2.8 2.8 0 0 1-4-4l1-1" />,
);
export const IconSearch = icon(
  <>
    <circle cx="7" cy="7" r="4.5" />
    <path d="M10.4 10.4L14 14" />
  </>,
);
export const IconLock = icon(
  <>
    <rect x="3.5" y="7" width="9" height="6.5" rx="1.5" />
    <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
  </>,
);
export const IconChevronRight = icon(<path d="M6 3.5L10.5 8 6 12.5" />);
export const IconArrowLeft = icon(<path d="M13 8H3.5M7 4.5L3.5 8 7 11.5" />);
export const IconRuns = icon(<path d="M2.5 4h11M2.5 8h11M2.5 12h7" />);
export const IconMatrix = icon(
  <>
    <rect x="2.5" y="2.5" width="4" height="4" rx="1" />
    <rect x="9.5" y="2.5" width="4" height="4" rx="1" />
    <rect x="2.5" y="9.5" width="4" height="4" rx="1" />
    <circle cx="11.5" cy="11.5" r="2" />
  </>,
);
export const IconPlug = icon(<path d="M6 2.5v3M10 2.5v3M4 5.5h8v2.5a4 4 0 0 1-8 0zM8 12v2" />);
export const IconSliders = icon(
  <>
    <path d="M2.5 4.5h3M8.5 4.5h5M2.5 11.5h7M12.5 11.5h1" />
    <circle cx="7" cy="4.5" r="1.5" />
    <circle cx="11" cy="11.5" r="1.5" />
  </>,
);

/** Two hollow agents (hearsay) and a solid tool (evidence): the product's idea in one mark. */
export function Logo({ size = 22, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden focusable="false" className={className}>
      <path d="M6.5 12h4.5M15 12h2" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <circle cx="4" cy="12" r="2.6" fill="none" stroke="currentColor" strokeWidth="2" />
      <circle cx="12.6" cy="12" r="2.6" fill="none" stroke="currentColor" strokeWidth="2" />
      <rect x="17.2" y="8.6" width="6.4" height="6.8" rx="1.6" fill="currentColor" />
    </svg>
  );
}
export const IconSun = icon(
  <>
    <circle cx="8" cy="8" r="2.75" />
    <path d="M8 1.5v1.25M8 13.25v1.25M1.5 8h1.25M13.25 8h1.25M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9" />
  </>,
);
export const IconMoon = icon(<path d="M13.25 9.6A5.5 5.5 0 1 1 6.4 2.75a4.4 4.4 0 0 0 6.85 6.85z" />);
export const IconMonitor = icon(
  <>
    <rect x="1.75" y="2.75" width="12.5" height="8.5" rx="1.5" />
    <path d="M5.75 14h4.5M8 11.25V14" />
  </>,
);
