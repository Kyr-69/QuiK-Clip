import React from 'react';
import {AbsoluteFill, OffthreadVideo} from 'remotion';

export type ClipOverlayProps = {
  videoSrc: string;
  hookText: string;
};

export const ClipOverlay: React.FC<ClipOverlayProps> = ({videoSrc, hookText}) => {
  return (
    <AbsoluteFill style={{backgroundColor: '#000'}}>
      {videoSrc ? (
        <OffthreadVideo src={videoSrc} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      ) : null}
      {hookText ? (
        <div
          style={{
            position: 'absolute',
            top: 160,
            width: '100%',
            textAlign: 'center',
            fontSize: 56,
            fontWeight: 800,
            color: '#fff',
            textShadow: '0 4px 18px rgba(0,0,0,0.85)',
            fontFamily: 'sans-serif',
          }}
        >
          {hookText}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
