import { useEffect, useState, type AnchorHTMLAttributes } from 'react';
import { ExternalLink, Github } from 'lucide-react';
import PillNav, { type PillNavItem } from '@/components/PillNav';
import { HeroSection } from '@/components/HeroSection';
import { MetricsAndStack } from '@/components/MetricsAndStack';
import { ReframeModesSection } from '@/components/ReframeModesSection';
import { PipelineSection } from '@/components/PipelineSection';
import { QuickstartMcpSection } from '@/components/QuickstartMcpSection';

const GITHUB_URL = 'https://github.com/Kyr-69/QuiK-Clip';

function SmartNavLink({ href, children, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const isExternal = Boolean(href && (href.startsWith('http://') || href.startsWith('https://')));
  return (
    <a
      href={href}
      target={isExternal ? '_blank' : undefined}
      rel={isExternal ? 'noopener noreferrer' : undefined}
      {...props}
    >
      {children}
    </a>
  );
}

function QuiKClipMark() {
  return (
    <svg viewBox="0 0 28 28" fill="none" className="h-5 w-5" aria-hidden="true">
      <rect x="5" y="2" width="18" height="24" rx="4.5" stroke="#F4F4F5" strokeWidth="2" />
      <path d="M11.5 9.5L18.5 14L11.5 18.5V9.5Z" fill="#FF0033" />
      <circle cx="14" cy="5.5" r="1.1" fill="#9146FF" />
    </svg>
  );
}

const NAV_ITEMS: PillNavItem[] = [
  { label: 'Overview', href: '#overview' },
  { label: 'Clip Styles', href: '#modes' },
  { label: 'How It Works', href: '#pipeline' },
  { label: 'Developers', href: '#mcp' },
  {
    label: 'GitHub',
    href: GITHUB_URL,
    icon: <ExternalLink className="h-3.5 w-3.5 opacity-80" />,
    ariaLabel: 'View QuiK-Clip on GitHub'
  }
];

export default function App() {
  const [activeHref, setActiveHref] = useState('#overview');

  useEffect(() => {
    const ids = ['overview', 'modes', 'pipeline', 'mcp'];
    const elements = ids
      .map(id => document.getElementById(id))
      .filter((el): el is HTMLElement => Boolean(el));

    if (!elements.length || typeof IntersectionObserver === 'undefined') return;

    const observer = new IntersectionObserver(
      entries => {
        const visible = entries
          .filter(entry => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target.id) {
          setActiveHref(`#${visible.target.id}`);
        }
      },
      { rootMargin: '-25% 0px -55% 0px', threshold: [0.1, 0.35, 0.6] }
    );

    elements.forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  return (
    <div className="min-h-screen overflow-x-clip bg-[#0B0B0D] text-[#F4F4F5]">
      {/* Sticky Top PillNav */}
      <header className="fixed inset-x-0 top-0 z-50 flex justify-center px-4 pt-4 pointer-events-none">
        <div className="pointer-events-auto max-w-full">
          <PillNav
            logo={<QuiKClipMark />}
            logoAlt="QuiK-Clip Home"
            logoHref="#overview"
            items={NAV_ITEMS}
            activeHref={activeHref}
            onItemClick={item => {
              if (item.href?.startsWith('#')) {
                setActiveHref(item.href);
              }
            }}
            linkComponent={SmartNavLink}
            theme="dark"
            layout="joined"
            size="md"
            surface="glass"
            itemStyle="plain"
            hoverEffect="glide"
            indicator="pill"
            highlightColor="#FF0033"
            highlightTextColor="#FFFFFF"
            barColor="rgba(18, 18, 22, 0.86)"
            textColor="#A1A1AA"
            intro={false}
            collapse="auto"
            ariaLabel="QuiK-Clip navigation"
          />
        </div>
      </header>

      <main>
        <HeroSection />
        <MetricsAndStack />
        <ReframeModesSection />
        <PipelineSection />
        <QuickstartMcpSection />
      </main>

      <footer className="border-t border-[#1E1E24] bg-[#0B0B0D] py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-5 text-xs text-[#A1A1AA] sm:flex-row sm:px-8">
          <div className="flex flex-col items-center gap-1.5 text-center sm:items-start sm:text-left">
            <div className="flex flex-wrap items-center justify-center gap-2.5 sm:justify-start">
              <QuiKClipMark />
              <span className="font-display font-semibold text-[#F4F4F5]">QuiK-Clip</span>
              <span className="text-[#3F3F4E]">·</span>
              <span>Free &amp; open-source · Built for Shorts, TikTok &amp; Reels</span>
            </div>
            <p className="text-[11px] text-[#8E8E99]">
              Under active development — features and clip templates are evolving.
            </p>
          </div>
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 font-mono text-xs text-[#A1A1AA] transition-colors hover:text-[#F4F4F5]"
          >
            <Github className="h-3.5 w-3.5 text-[#9146FF]" />
            github.com/Kyr-69/QuiK-Clip
          </a>
        </div>
      </footer>
    </div>
  );
}
