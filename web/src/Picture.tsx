import { useState } from "react";

/** Pictures are the one thing loaded from the internet: Wikimedia Commons hosts them. */
const file = (name: string) => decodeURIComponent(name);
const source = (name: string, width: number) =>
  `https://commons.wikimedia.org/wiki/Special:FilePath/${encodeURIComponent(file(name))}?width=${width}`;

export function Picture({ name, alt, width, className }: { name?: string | null; alt: string; width: number; className: string }) {
  const [failed, setFailed] = useState(false);
  if (!name || failed) return <span aria-hidden="true" className={`block bg-mist ${className}`} />;
  return (
    <img
      src={source(name, width)} alt={alt} loading="lazy" decoding="async" referrerPolicy="no-referrer"
      onError={() => setFailed(true)} className={`bg-mist object-cover ${className}`}
    />
  );
}

export function PictureCredit({ name }: { name: string }) {
  return (
    <a className="link text-small" target="_blank" rel="noreferrer"
      href={`https://commons.wikimedia.org/wiki/File:${encodeURIComponent(file(name).replaceAll(" ", "_"))}`}>
      Photo credit and licence
    </a>
  );
}
