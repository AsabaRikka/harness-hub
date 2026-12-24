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
          <stop offset="0%" stopColor="#1E1B4B" />
          <stop offset="48%" stopColor="#3730A3" />
          <stop offset="100%" stopColor="#0284C7" />
        </linearGradient>
        <radialGradient id="hh-top-glow" cx="18" cy="14" r="34" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#A5B4FC" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#3730A3" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="hh-btm-glow" cx="50" cy="52" r="28" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#2DD4BF" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#0284C7" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="hh-arc1" x1="13" y1="24" x2="49" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#E0E7FF" stopOpacity="0.25" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.95" />
        </linearGradient>
        <linearGradient id="hh-arc2" x1="51" y1="40" x2="15" y2="44" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#99F6E4" stopOpacity="0.30" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.95" />
        </linearGradient>
        <linearGradient id="hh-star" x1="32" y1="16" x2="32" y2="48" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FFFFFF" />
          <stop offset="100%" stopColor="#DBEAFE" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#hh-bg)" />
      <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#hh-top-glow)" />
      <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#hh-btm-glow)" />
      <path d="M13.2 25.2A20 20 0 0 1 48.4 20.5" stroke="url(#hh-arc1)" strokeWidth="4.2" strokeLinecap="round" />
      <path d="M50.8 38.8A20 20 0 0 1 15.6 43.5" stroke="url(#hh-arc2)" strokeWidth="4.2" strokeLinecap="round" />
      <path d="M32 16.5C33.5 26 38 30.5 47.5 32C38 33.5 33.5 38 32 47.5C30.5 38 26 33.5 16.5 32C26 30.5 30.5 26 32 16.5Z" fill="url(#hh-star)" />
    </svg>
  );
}
