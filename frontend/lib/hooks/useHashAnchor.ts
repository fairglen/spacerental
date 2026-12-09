import { useEffect } from 'react'

// How long after the page finished loading a late layout shift is still
// corrected, and the longest the position is ever held.
const SETTLE_MS = 1500
const GIVE_UP_MS = 10_000
// The customer taking over: from the first of these the position is theirs.
const TAKEOVER_EVENTS = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const

/**
 * Land on `#<id>` when its element arrives after the navigation that named
 * it (U07).
 *
 * A browser (direct load) and Next's router (client-side navigation) both
 * scroll to a hash target once, when the page first renders. The rooms page
 * renders a skeleton first, so by the time the element exists nobody scrolls
 * to it. This does: as soon as `present` says the element is in the document
 * it is brought to the top — its `scroll-margin-top` keeps it clear of the
 * sticky bar — and takes focus if it is focusable.
 *
 * Then the position is held while the page settles: anything above the
 * element that changes size afterwards (a web font swapping in, content that
 * loads late) would push it away again. Chrome and Firefox anchor the scroll
 * position by themselves; Safari does not. The hold ends the moment the
 * customer scrolls, taps or types, or shortly after the page's load event,
 * so it never argues with them.
 */
export function useHashAnchor(id: string, present: boolean): void {
  useEffect(() => {
    if (!present || window.location.hash !== `#${id}`) return
    const target = document.getElementById(id)
    if (!target) return

    const align = () => target.scrollIntoView({ block: 'start' })
    align()
    if (target.hasAttribute('tabindex')) target.focus({ preventScroll: true })

    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(align) : null
    const timers: number[] = []
    let released = false
    const release = () => {
      if (released) return
      released = true
      observer?.disconnect()
      TAKEOVER_EVENTS.forEach((type) => window.removeEventListener(type, release, true))
      window.removeEventListener('load', settle)
      timers.forEach((timer) => window.clearTimeout(timer))
    }
    function settle() {
      timers.push(window.setTimeout(release, SETTLE_MS))
    }
    TAKEOVER_EVENTS.forEach((type) => window.addEventListener(type, release, { capture: true, passive: true }))
    if (document.readyState === 'complete') settle()
    else window.addEventListener('load', settle, { once: true })
    timers.push(window.setTimeout(release, GIVE_UP_MS))
    // The body grows or shrinks with whatever changes above or below.
    observer?.observe(document.body)
    return release
  }, [id, present])
}
