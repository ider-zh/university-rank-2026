import type { ComponentProps } from 'react';
import { campusDisplay } from '../lib/campus-display.mjs';

type Props = ComponentProps<'img'> & {
  school: string;
  digest?: string;
  frame: 'cover' | 'main' | 'thumb' | 'dialog';
};

// Swap the rendered axes, keeping the original WebP and its intrinsic dimensions.
export default function CampusPhoto({ school, digest, frame, ...image }: Props) {
  if (campusDisplay(school, digest) !== 'clockwise') return <img {...image} />;
  const cover = frame === 'cover';
  return <span className={image.className} style={{
    display: 'block', position: cover ? 'absolute' : 'relative', overflow: 'hidden',
    containerType: 'size', height: frame === 'dialog' ? '62dvh' : undefined,
  }}>
    <img {...image} className={undefined} style={{
      position: 'absolute', top: '50%', left: '50%', width: '100cqh', height: '100cqw',
      maxWidth: 'none', maxHeight: 'none', transform: 'translate(-50%, -50%) rotate(90deg)',
      objectFit: cover || frame === 'thumb' ? 'cover' : 'contain',
    }} />
  </span>;
}
