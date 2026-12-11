export function ConciergeServiceIcon({ kind }: { kind: string }) {
  return <svg className="concierge-service-art" viewBox="0 0 120 120" fill="none" stroke="currentColor" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {kind === 'water' ? <>
      <rect x="46" y="8" width="28" height="13" rx="4" fill="currentColor" stroke="none" />
      <path d="M48 25v12L34 51v48a10 10 0 0 0 10 10h32a10 10 0 0 0 10-10V51L72 37V25Z" />
      <path d="M36 65h48v29H36Z" fill="currentColor" fillOpacity=".18" stroke="none" />
      <path d="M35 65h50M35 94h50M60 72c-4 6-7 9-7 12a7 7 0 0 0 14 0c0-3-3-6-7-12Z" strokeWidth="3" />
    </> : kind === 'towel' ? <>
      <path d="M19 22h71a10 10 0 0 1 10 10v66H29a10 10 0 0 1-10-10Z" fill="currentColor" fillOpacity=".12" />
      <path d="M19 32a10 10 0 0 1 20 0v56a10 10 0 0 1-20 0M39 32h61M48 76h43M48 85h43" />
      <path d="M46 99v8m11-8v8m11-8v8m11-8v8m11-8v8m10-8v8" strokeWidth="3" />
    </> : <>
      <circle cx="55" cy="28" r="14" fill="currentColor" stroke="none" />
      <path d="M44 49h22a8 8 0 0 1 8 8v27H36V57a8 8 0 0 1 8-8Z" fill="currentColor" stroke="none" />
      <path d="M41 56 28 68v18M69 55l18-17V17" strokeWidth="10" />
      <path d="M45 79v28m20-28v28" strokeWidth="12" />
      <path d="m100 14 6-4m-6 15h9M76 8l-3-5" strokeWidth="3" />
    </>}
  </svg>;
}

