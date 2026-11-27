import React from 'react';
import {Composition} from 'remotion';
import {ClipOverlay, ClipOverlayProps} from './ClipOverlay';

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="ClipOverlay"
      component={ClipOverlay}
      durationInFrames={600}
      fps={60}
      width={1080}
      height={1920}
      defaultProps={{
        videoSrc: '',
        hookText: 'WAIT FOR IT',
      } satisfies ClipOverlayProps}
    />
  );
};
