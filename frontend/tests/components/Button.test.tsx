import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Button } from '@/components/ui/button'

describe('Button hover feedback', () => {
  // The hero sits on `accent`; a hover that fades to `accent` is no hover
  // there. Transparent variants tint with the primary instead, which shows
  // on any background.
  it.each(['outline', 'ghost'] as const)('%s does not hover to the accent colour', (variant) => {
    render(<Button variant={variant}>x</Button>)
    const classes = screen.getByRole('button').className.split(' ')
    expect(classes).not.toContain('hover:bg-accent')
    expect(classes.some((c) => c.startsWith('hover:bg-primary/'))).toBe(true)
  })

  it.each(['default', 'outline', 'ghost', 'secondary', 'destructive'] as const)(
    '%s shows the pointer cursor (Tailwind 4 no longer sets it on buttons)',
    (variant) => {
      render(<Button variant={variant}>x</Button>)
      expect(screen.getByRole('button')).toHaveClass('cursor-pointer')
    },
  )
})
