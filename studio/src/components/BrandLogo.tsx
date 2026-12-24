interface Props {
  size?: number;
  className?: string;
}

export function BrandLogo({ size = 32, className = '' }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="Harness Hub Logo"
    >
      <defs>
        <linearGradient id="hh-bg" x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0F172A" />
          <stop offset="55%" stopColor="#13223E" />
          <stop offset="100%" stopColor="#0B1325" />
        </linearGradient>
        <radialGradient id="hh-glow" cx="32" cy="32" r="28" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#38BDF8" stopOpacity="0.32" />
          <stop offset="65%" stopColor="#6366F1" stopOpacity="0.10" />
          <stop offset="100%" stopColor="#0F172A" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="hh-rail-l" x1="18" y1="14" x2="18" y2="50" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34D399" />
          <stop offset="100%" stopColor="#38BDF8" />
        </linearGradient>
        <linearGradient id="hh-rail-r" x1="46" y1="14" x2="46" y2="50" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#38BDF8" />
          <stop offset="100%" stopColor="#818CF8" />
        </linearGradient>
        <linearGradient id="hh-bridge" x1="18" y1="32" x2="46" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34D399" />
          <stop offset="50%" stopColor="#38BDF8" />
          <stop offset="100%" stopColor="#818CF8" />
        </linearGradient>
        <linearGradient id="hh-rim" x1="8" y1="4" x2="56" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#94A3B8" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#38BDF8" stopOpacity="0.22" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="15" fill="url(#hh-bg)" />
      <rect x="2" y="2" width="60" height="60" rx="15" fill="url(#hh-glow)" />
      <rect x="2.75" y="2.75" width="58.5" height="58.5" rx="14.25" stroke="url(#hh-rim)" strokeWidth="1.5" />
      <rect x="15" y="14" width="7" height="36" rx="3.5" fill="url(#hh-rail-l)" />
      <rect x="42" y="14" width="7" height="36" rx="3.5" fill="url(#hh-rail-r)" />
      <rect x="19" y="28.5" width="26" height="7" rx="3.5" fill="url(#hh-bridge)" />
      <circle cx="32" cy="32" r="5.5" fill="#0F172A" stroke="#F8FAFC" strokeWidth="2.4" />
      <circle cx="32" cy="32" r="2" fill="#34D399" />
    </svg>
  );
}
