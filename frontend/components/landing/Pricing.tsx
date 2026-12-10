'use client'
import Link from 'next/link'
import { Check } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { PackageBuyButton } from '@/components/packages/PackageBuyButton'
import { spacesApi, packagesApi } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'
import { formatCurrency } from '@/lib/utils'
import { useLocale, useT } from '@/lib/i18n'
import type { Package } from '@/types'

type PlanCopy = {
  name: string
  price: string
  unit: string
  desc: string
  features: string[]
  highlighted: boolean
  badge?: string
}

function PlanCard({ plan, children }: { plan: PlanCopy; children: React.ReactNode }) {
  return (
    <Card className={plan.highlighted ? 'border-primary border-2 shadow-lg relative' : 'relative'}>
      {plan.badge && (
        <div className="absolute -top-3 left-1/2 -translate-x-1/2">
          <Badge className="bg-primary text-primary-foreground px-3 py-1">{plan.badge}</Badge>
        </div>
      )}
      <CardHeader className="text-center pb-2">
        <CardTitle className="text-lg">{plan.name}</CardTitle>
        {/* No own top margins inside the header: its space-y-1.5 spaces the
            children (on Tailwind 3 that rule overrode mt-*; on 4 both apply). */}
        <div>
          <span className="text-4xl font-bold text-foreground">{plan.price}</span>
          <span className="text-sm text-muted-foreground ml-1">{plan.unit}</span>
        </div>
        <p className="text-xs text-muted-foreground">{plan.desc}</p>
      </CardHeader>
      <CardContent>
        <ul className="space-y-2 mb-6">
          {plan.features.map((f) => (
            <li key={f} className="flex items-center gap-2 text-sm text-muted-foreground">
              <Check className="h-4 w-4 text-primary shrink-0" />
              {f}
            </li>
          ))}
        </ul>
        {children}
      </CardContent>
    </Card>
  )
}

function SkeletonCard() {
  return (
    <Card>
      <CardHeader className="text-center pb-2">
        <Skeleton className="h-6 w-32 mx-auto" />
        <Skeleton className="h-10 w-24 mx-auto" />
        <Skeleton className="h-3 w-40 mx-auto" />
      </CardHeader>
      <CardContent className="space-y-2">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-10 w-full" />
      </CardContent>
    </Card>
  )
}

/**
 * Every number on these cards comes from the API (C06): packages from
 * `GET /packages?org_id`, the hourly rate from the rooms of the first public
 * space. Only the wording is translated copy. Each pack shows what one of its
 * hours costs (price ÷ hours), next to the pay-as-you-go hour when the pack is
 * the cheaper of the two (U06); "best value" is the lowest price per hour
 * rather than a marketing claim. Amounts follow the visitor's language.
 */
export function Pricing() {
  const t = useT()
  const [locale] = useLocale()
  const money = (amount: number) => formatCurrency(amount, locale)

  // Packages are org-scoped (§4) and this is a public landing page with no
  // org context of its own, so resolve the one seeded org through the public
  // spaces list — consistent with the single-main-space scoping decision.
  // Same key and fetcher as SpaceCards on the landing page, so React Query
  // serves one /spaces response to both instead of spending a second
  // public-tier request.
  const spaceQuery = useQuery({
    queryKey: queryKeys.spaces,
    queryFn: () => spacesApi.list(),
    staleTime: 5 * 60 * 1000,
  })
  const firstSpace = spaceQuery.data?.[0]
  const orgId = firstSpace?.org_id
  const spaceId = firstSpace?.id

  const packagesQuery = useQuery({
    queryKey: queryKeys.pricingPackages(orgId ?? ''),
    queryFn: () => packagesApi.list(orgId as string),
    enabled: !!orgId,
    staleTime: 5 * 60 * 1000,
  })

  // The same key as the room cards above and the space page, read for its
  // rooms: one /spaces/{id} per page load serves both blocks (P1.2 — with a
  // key of its own this block used to request it a second time), and the
  // server's hydrated answer lands here too.
  const roomsQuery = useQuery({
    queryKey: queryKeys.space(spaceId ?? ''),
    queryFn: () => spacesApi.get(spaceId as string),
    select: (detail) => detail.rooms,
    enabled: !!spaceId,
    staleTime: 5 * 60 * 1000,
  })

  const rates = (roomsQuery.data ?? []).filter((r) => r.is_active).map((r) => r.hourly_rate)
  const hourlyRate = rates.length > 0 ? Math.min(...rates) : null
  const ratesDiffer = rates.length > 1 && Math.max(...rates) !== hourlyRate

  const isLoading = spaceQuery.isLoading || packagesQuery.isLoading || (!!spaceId && roomsQuery.isLoading)
  // The rooms request is the source of the hourly rate and of every
  // comparison with it, so its failure is a pricing failure too.
  const packagesFailed = spaceQuery.isError || packagesQuery.isError || roomsQuery.isError
  const packages: Package[] = [...(packagesQuery.data ?? [])].sort((a, b) => a.hours - b.hours)
  const bestValueId =
    packages.length > 1
      ? packages.reduce((best, p) => (p.price / p.hours < best.price / best.hours ? p : best)).id
      : null

  // The pay-as-you-go hour as it is shown: "desde" in front when the rooms
  // do not all cost the same, and the lowest of them is the one quoted.
  const paygPrice =
    hourlyRate === null ? null : ratesDiffer ? `${t('pricing.hourly_plan_from')} ${money(hourlyRate)}` : money(hourlyRate)

  const hourlyPlan: PlanCopy = {
    name: t('pricing.hourly_plan_name'),
    price: paygPrice ?? t('pricing.hourly_plan_price_unknown'),
    unit: hourlyRate === null ? '' : t('pricing.hourly_plan_unit'),
    desc: t('pricing.hourly_plan_desc'),
    features: [
      t('pricing.hourly_plan_feature_1'),
      t('pricing.hourly_plan_feature_2'),
      t('pricing.hourly_plan_feature_3'),
    ],
    highlighted: false,
  }

  const packagePlan = (pkg: Package): PlanCopy => {
    const features = [
      t('pricing.pack_prepaid_feature', { hours: pkg.hours }),
      t('pricing.pack_validity', { days: pkg.validity_days }),
    ]
    if (pkg.hours > 0) {
      const perHour = pkg.price / pkg.hours
      // Compared to the cent, as displayed: a pack whose hour rounds to the
      // pay-as-you-go price is not "cheaper", and one that costs the same or
      // more per hour — or whose rate is unknown — shows its own price only.
      const cheaper = hourlyRate !== null && Math.round(perHour * 100) < Math.round(hourlyRate * 100)
      features.push(
        cheaper && paygPrice !== null
          ? t('pricing.pack_per_hour_vs_payg', { price: money(perHour), payg: paygPrice })
          : t('pricing.pack_per_hour', { price: money(perHour) }),
      )
    }
    return {
      name: pkg.name,
      price: money(pkg.price),
      unit: t('pricing.pack_hours_unit', { hours: pkg.hours }),
      desc: t('pricing.pack_validity', { days: pkg.validity_days }),
      features,
      highlighted: pkg.id === bestValueId,
      badge: pkg.id === bestValueId ? t('pricing.best_value_badge') : undefined,
    }
  }

  return (
    <section id="precos" className="py-20 bg-white">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="text-center mb-12">
          <h2 className="text-3xl font-bold text-foreground mb-4">{t('pricing.section_title')}</h2>
          <p className="text-muted-foreground">{t('pricing.section_description')}</p>
        </div>
        {isLoading && (
          <p role="status" className="sr-only">{t('pricing.loading')}</p>
        )}
        {packagesFailed && !isLoading && (
          <div role="alert" className="mx-auto mb-6 flex max-w-4xl flex-wrap items-center justify-between gap-2 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
            <span>{t('pricing.error')}</span>
            <button
              type="button"
              className="font-medium underline"
              onClick={() => {
                if (spaceQuery.isError) spaceQuery.refetch()
                if (packagesQuery.isError) packagesQuery.refetch()
                if (roomsQuery.isError) roomsQuery.refetch()
              }}
            >
              {t('pricing.retry')}
            </button>
          </div>
        )}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 max-w-4xl mx-auto">
          {isLoading ? (
            <>
              <SkeletonCard />
              <SkeletonCard />
              <SkeletonCard />
            </>
          ) : (
            <>
              <PlanCard plan={hourlyPlan}>
                <Button asChild variant="outline" className="w-full">
                  <Link href="/spaces">{t('pricing.hourly_plan_cta')}</Link>
                </Button>
              </PlanCard>
              {packages.map((pkg) => (
                <PlanCard key={pkg.id} plan={packagePlan(pkg)}>
                  <PackageBuyButton pkg={pkg} variant={pkg.id === bestValueId ? 'default' : 'outline'} />
                </PlanCard>
              ))}
              {!packagesFailed && packages.length === 0 && (
                <Card className="md:col-span-2">
                  <CardContent className="p-8 text-center text-muted-foreground">{t('pricing.no_packs')}</CardContent>
                </Card>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  )
}
