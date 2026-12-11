import ci from './assets/brand/keti-ci.png';

// View the original KETI symbol without stretching or recoloring the official artwork.
export function KetiLogo() {
  return <svg className="keti-logo" viewBox="22 18 210 112" aria-hidden="true" focusable="false">
    <image href={ci} width="584" height="147" />
  </svg>;
}
