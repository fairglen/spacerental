import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render } from '@testing-library/react'
import { useHashAnchor } from '@/lib/hooks/useHashAnchor'

// U07: the element a hash names arrives after the navigation did (the rooms
// page renders a skeleton first), so the page lands on it itself — and keeps
// it there while things above settle, until the customer takes over.

const scrollIntoView = vi.fn()
let resizeCallbacks: Array<() => void> = []
const disconnect = vi.fn()

function Page({ present }: { present: boolean }) {
  useHashAnchor('salas', present)
  return present ? <h2 id="salas" tabIndex={-1}>Salas Disponíveis</h2> : <p>a carregar</p>
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  resizeCallbacks = []
  Element.prototype.scrollIntoView = scrollIntoView
  // Like the real one: a disconnected observer is never called again.
  vi.stubGlobal('ResizeObserver', class {
    constructor(private callback: () => void) { resizeCallbacks.push(callback) }
    observe() {}
    unobserve() {}
    disconnect() {
      resizeCallbacks = resizeCallbacks.filter((callback) => callback !== this.callback)
      disconnect()
    }
  })
  window.history.replaceState(null, '', '/spaces#salas')
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

const layoutChanged = () => resizeCallbacks.forEach((callback) => callback())

describe('useHashAnchor', () => {
  it('does nothing until the element exists, then brings it to the top and focuses it', () => {
    const { rerender, getByRole } = render(<Page present={false} />)
    expect(scrollIntoView).not.toHaveBeenCalled()

    rerender(<Page present />)
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'start' })
    expect(scrollIntoView.mock.instances[0]).toBe(getByRole('heading'))
    expect(document.activeElement).toBe(getByRole('heading'))
  })

  it('leaves the page alone when the URL names no hash, or another one', () => {
    window.history.replaceState(null, '', '/spaces')
    const { unmount } = render(<Page present />)
    expect(scrollIntoView).not.toHaveBeenCalled()
    unmount()

    window.history.replaceState(null, '', '/spaces#onde-estamos')
    render(<Page present />)
    expect(scrollIntoView).not.toHaveBeenCalled()
  })

  it('comes back to the element when the layout shifts after it landed', () => {
    render(<Page present />)
    layoutChanged()
    layoutChanged()
    expect(scrollIntoView).toHaveBeenCalledTimes(3)
  })

  it.each(['wheel', 'touchstart', 'keydown', 'mousedown'])('lets go for good on %s: the position is the customer’s', (type) => {
    render(<Page present />)
    window.dispatchEvent(new Event(type))
    expect(disconnect).toHaveBeenCalledTimes(1)
    layoutChanged()
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('lets go shortly after the page has loaded', () => {
    // jsdom's document is already `complete`: the settle clock starts at once.
    render(<Page present />)
    vi.advanceTimersByTime(1400)
    expect(disconnect).not.toHaveBeenCalled()
    vi.advanceTimersByTime(200)
    expect(disconnect).toHaveBeenCalledTimes(1)
  })

  it('waits for the load event on a page that is still loading, and never holds on forever', () => {
    const readyState = vi.spyOn(document, 'readyState', 'get').mockReturnValue('interactive')
    try {
      const first = render(<Page present />)
      vi.advanceTimersByTime(5000)
      expect(disconnect).not.toHaveBeenCalled()
      window.dispatchEvent(new Event('load'))
      vi.advanceTimersByTime(1500)
      expect(disconnect).toHaveBeenCalledTimes(1)
      first.unmount()

      // A load event that never comes (a subresource that hangs).
      render(<Page present />)
      vi.advanceTimersByTime(10_000)
      expect(disconnect).toHaveBeenCalledTimes(2)
    } finally {
      readyState.mockRestore()
    }
  })

  it('stops with the page that asked', () => {
    const { unmount } = render(<Page present />)
    unmount()
    expect(disconnect).toHaveBeenCalledTimes(1)
    layoutChanged()
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })
})
