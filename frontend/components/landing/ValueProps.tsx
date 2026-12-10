'use client'
import { Armchair, Calendar, UserCheck, Wallet } from 'lucide-react'
import { useT } from '@/lib/i18n'

export function ValueProps() {
  const t = useT()
  // U04: four cards, in the owner's order. What the first one lists is what
  // every room's tags say (backend/app/site_facts.py).
  const props = [
    {
      icon: Armchair,
      title: t('valueProps.equipped_title'),
      desc: t('valueProps.equipped_desc'),
    },
    {
      icon: Calendar,
      title: t('valueProps.booking_title'),
      desc: t('valueProps.booking_desc'),
    },
    {
      icon: UserCheck,
      title: t('valueProps.autonomy_title'),
      desc: t('valueProps.autonomy_desc'),
    },
    {
      icon: Wallet,
      title: t('valueProps.pricing_title'),
      desc: t('valueProps.pricing_desc'),
    },
  ]
  return (
    <section className="py-16 bg-white">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        {/* One column on a phone, two by two on a tablet, four across from
            1024px; a grid row stretches its cards to one height. */}
        <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-8" data-testid="value-props">
          {props.map((p) => (
            <li key={p.title} className="flex h-full flex-col items-center text-center p-6">
              <div className="mb-4 flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-accent">
                <p.icon className="h-6 w-6 text-primary" aria-hidden />
              </div>
              <h3 className="text-lg font-semibold text-foreground mb-2">{p.title}</h3>
              <p className="text-sm text-muted-foreground">{p.desc}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
