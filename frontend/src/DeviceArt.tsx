import { useId } from 'react';

export function ShoeArt({ active = false }: { active?: boolean }) {
  const id = useId().replace(/:/g, '');
  return <svg className="device-art shoe-art" viewBox="0 0 300 350" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id={id + 'case'} x1="81" y1="40" x2="236" y2="290" gradientUnits="userSpaceOnUse"><stop stopColor="#eeeae2" /><stop offset="1" stopColor="#c5c1b8" /></linearGradient>
      <linearGradient id={id + 'side'} x1="213" y1="60" x2="245" y2="280"><stop stopColor="#b9b6ac" /><stop offset="1" stopColor="#8f9289" /></linearGradient>
      <linearGradient id={id + 'glass'} x1="100" y1="100" x2="200" y2="240"><stop stopColor={active ? '#758c73' : '#747d70'} /><stop offset="1" stopColor="#465648" /></linearGradient>
      <filter id={id + 'shadow'} x="0" y="0" width="300" height="350" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="10" /></filter>
    </defs>
    <ellipse cx="164" cy="310" rx="86" ry="14" fill="#3e4c3c" opacity=".13" filter={`url(#${id}shadow)`} />
    <path d="M93 37 228 48q10 1 10 13v224q0 13-12 16l-21 6V60L93 49Z" fill={`url(#${id}side)`} />
    <path d="M87 45q0-14 14-13l103 8q15 1 15 16v239q0 14-15 15L98 299q-12-1-12-16Z" fill={`url(#${id}case)`} />
    <path d="m96 75 113 8v93l-113-8Z" fill={`url(#${id}glass)`} />
    <path d="m96 183 113 8v95l-113-10Z" fill={`url(#${id}glass)`} />
    <path d="m103 81 96 7v3l-96-7ZM103 189l96 8v3l-96-8Z" fill="#e5efd5" opacity=".8" />
    <path d="m202 113 2 42m-2 66v42" stroke="#d7d9cd" strokeWidth="3" strokeLinecap="round" />
    <path d="m108 157 80 6m-80 104 80 6" stroke="#8c9b88" strokeWidth="2" />
    <path d="m115 128 12-11 12 14 24 9q7 2 6 7l-52-3q-8-1-2-16Z" fill="#e2d8c5" />
    <path d="m117 144 49 3m-36-22 11 2m-8 3 12 2" stroke="#9e9a86" strokeWidth="2" strokeLinecap="round" />
    <path d="m120 232 11-8 12 12 28 8q6 1 4 7l-56-5Z" fill="#b9c5b0" />
    <path d="m121 246 52 5m-38-18 10 2m-7 3 12 2" stroke="#77856d" strokeWidth="2" strokeLinecap="round" />
    <path d="m113 54 45 4" stroke="#62685d" strokeWidth="2" strokeLinecap="round" />
    <circle cx="191" cy="62" r="3" fill={active ? '#b8d7a0' : '#899082'} />
    <path d="m101 299v8m102 3v7" stroke="#6f746b" strokeWidth="5" strokeLinecap="round" />
    <path d="m106 94 11 61m-11 44 11 61" stroke="white" strokeOpacity=".07" strokeWidth="8" />
  </svg>;
}

export function WineArt({ lit = false }: { lit?: boolean }) {
  const id = useId().replace(/:/g, '');
  return <svg className="device-art wine-art" viewBox="0 0 300 350" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id={id + 'frame'} x1="83" y1="48" x2="225" y2="296" gradientUnits="userSpaceOnUse"><stop stopColor="#555b5b" /><stop offset="1" stopColor="#252d2d" /></linearGradient>
      <linearGradient id={id + 'glass'} x1="109" y1="84" x2="207" y2="280" gradientUnits="userSpaceOnUse"><stop stopColor={lit ? '#777053' : '#3c4847'} /><stop offset="1" stopColor="#192b29" /></linearGradient>
      <filter id={id + 'shadow'} x="0" y="0" width="300" height="350" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="10" /></filter>
    </defs>
    <ellipse cx="166" cy="309" rx="85" ry="13" fill="#183f37" opacity=".17" filter={`url(#${id}shadow)`} />
    <path d="m203 35 35 16q7 3 7 14v220q0 14-13 18l-20 7Z" fill="#293737" />
    <path d="m91 40 115-9q15-1 15 15v249q0 12-14 14l-112-8q-10 0-10-14V54q0-13 6-14Z" fill={`url(#${id}frame)`} />
    <path d="m98 74 110-7v218l-110-6Z" fill={`url(#${id}glass)`} />
    {[104, 150, 197, 245].map((y, row) => <g key={y}>
      {[112, 140, 168].map((x, col) => <g key={x} transform={`translate(${x} ${y}) rotate(4)`}>
        <path d="M8 0h6v9l4 7v20q0 4-4 4H7q-4 0-4-4V16l5-7Z" fill={col === 1 ? '#85826a' : row % 2 ? '#455e44' : '#657253'} />
        <path d="M7 19h8v12H7Z" fill={col === 1 ? '#d6c5a6' : '#d8d5bf'} opacity=".9" />
        <path d="M8 0h6v5H8Z" fill={col === 2 ? '#763d3e' : '#c4ae85'} />
      </g>)}
      <path d={`m104 ${y + 43} 95 4`} stroke="#ab9776" strokeWidth="3" />
    </g>)}
    <path d="m202 111 0 122" stroke="#a6b1aa" strokeWidth="4" strokeLinecap="round" />
    <path d="m111 87 15 169" stroke="white" strokeWidth="9" strokeOpacity=".045" />
    <path d="m109 54 32-2" stroke="#b7bfb7" strokeWidth="2" strokeLinecap="round" />
    <circle cx="192" cy="49" r="2.5" fill="#bdd3c4" />
    <path d="m102 300v9m104-1v7" stroke="#293332" strokeWidth="5" strokeLinecap="round" />
  </svg>;
}
