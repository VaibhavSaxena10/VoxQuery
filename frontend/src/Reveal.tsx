import { useEffect, useRef, type ReactNode } from "react";

/** A section that rises into place once, when it first scrolls into view. */
export function Reveal({ children, className = "", labelledBy }: { children: ReactNode; className?: string; labelledBy?: string }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) { el.classList.add("is-in"); io.disconnect(); }
    }, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return <section ref={ref} className={`reveal ${className}`} aria-labelledby={labelledBy}>{children}</section>;
}
