'use client'
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { adminApi } from '@/lib/api'
import type { Api } from '@/lib/api'
import { parsePaygPrice, paygPriceFieldValue, pricingQueryKey } from '@/lib/admin/paygPrice'
import { parseApiError } from '@/components/admin/crud/apiErrors'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { useToast } from '@/components/ui/toast'
import { formatCurrency } from '@/lib/utils'

function listed(rates: number[]): string {
  // An arrow, not the bare function: `map` would hand the index to any
  // second parameter `formatCurrency` has or gains (U06 adds a locale).
  const amounts = rates.map((rate) => formatCurrency(rate))
  if (amounts.length <= 1) return amounts.join('')
  return `${amounts.slice(0, -1).join(', ')} e ${amounts[amounts.length - 1]}`
}

/**
 * "Preço avulso" (U05): the price of one hour booked without a pack — one
 * per organisation, the same in every room — edited here, above the packs
 * whose prices it sits next to. A change is confirmed before it is sent: it
 * is what every new booking is charged from that moment on. Bookings already
 * made and packs already bought keep what they were charged.
 */
export function PaygPriceCard({ api, enabled, orgId }: { api: Api; enabled: boolean; orgId: string | null }) {
  const qc = useQueryClient()
  const { toast } = useToast()
  const pricing = useQuery({ queryKey: pricingQueryKey(orgId), queryFn: () => adminApi.getPricing(api), enabled })
  const current = pricing.data?.hourly_rate ?? null
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  // The amount waiting for the operator's "Confirmar", as the API takes it.
  const [confirming, setConfirming] = useState<string | null>(null)
  useEffect(() => {
    if (pricing.data) setText(pricing.data.hourly_rate === null ? '' : paygPriceFieldValue(pricing.data.hourly_rate))
  }, [pricing.data])

  const save = useMutation({
    mutationFn: (value: string) => adminApi.updatePricing(value, api),
    onSuccess: async (saved) => {
      qc.setQueryData(pricingQueryKey(orgId), saved)
      setConfirming(null)
      toast({ title: 'Preço avulso guardado.', variant: 'success' })
      // Every room now carries it: the operator's lists and the public pages.
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['admin', 'rooms'] }),
        qc.invalidateQueries({ queryKey: ['admin', 'spaces'] }),
        qc.invalidateQueries({ queryKey: ['admin', 'history'] }),
        qc.invalidateQueries({ queryKey: ['spaces'] }),
        qc.invalidateQueries({ queryKey: ['space'] }),
      ])
    },
    onError: (err) => {
      const fallback = 'Não foi possível guardar o preço.'
      setConfirming(null)
      setError(parseApiError(err, fallback).message ?? fallback)
    },
  })

  const parsed = parsePaygPrice(text)
  const unchanged = parsed.ok && current !== null && Number(parsed.value) === current

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!parsed.ok) { setError(parsed.error); return }
    setError(null)
    setConfirming(parsed.value)
  }

  return (
    <section aria-labelledby="payg-price-title" className="mb-8 rounded-xl border border-border bg-white p-5" data-testid="payg-price-card">
      <h2 id="payg-price-title" className="text-base font-semibold text-foreground">Preço avulso</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
        O preço de uma hora reservada sem pack, igual em todas as salas. Vale para as novas reservas: as reservas já feitas e os packs já comprados não mudam.
      </p>
      {pricing.isLoading && <Skeleton className="mt-4 h-10 w-64 rounded-lg" />}
      {pricing.isError && (
        <p role="alert" className="mt-4 text-sm text-red-600">
          Não foi possível carregar o preço avulso.{' '}
          <button type="button" className="underline" onClick={() => pricing.refetch()}>Tentar novamente</button>
        </p>
      )}
      {pricing.data && (
        <>
          {current === null && (
            <p role="status" className="mt-4 max-w-2xl rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-foreground">
              {pricing.data.room_rates.length > 1
                ? `Ainda não há um preço único: as salas têm preços diferentes (${listed(pricing.data.room_rates)} por hora) e cada uma cobra o seu. Ao guardar um preço aqui, passa a ser esse em todas as salas.`
                : pricing.data.room_rates.length === 1
                  ? `Ainda não há um preço avulso definido: as salas cobram ${listed(pricing.data.room_rates)} por hora, indicado sala a sala. Ao guardar um preço aqui, passa a ser esse em todas as salas.`
                  : 'Ainda não há um preço avulso definido. Guarde-o aqui e todas as salas que criar passam a tê-lo.'}
            </p>
          )}
          <form onSubmit={submit} noValidate className="mt-4 flex flex-wrap items-end gap-3" aria-label="Preço avulso">
            <div className="min-w-0 max-w-full">
              <Label htmlFor="payg-price">Preço por hora (€)</Label>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <Input
                  id="payg-price"
                  inputMode="decimal"
                  autoComplete="off"
                  className="w-32 max-w-full"
                  placeholder="12,50"
                  value={text}
                  onChange={(e) => { setText(e.target.value); setError(null) }}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? 'payg-price-error' : 'payg-price-hint'}
                />
                <span className="text-sm text-muted-foreground" aria-hidden>€ / hora</span>
              </div>
            </div>
            <Button type="submit" className="max-w-full" disabled={save.isPending || unchanged}>Guardar preço</Button>
          </form>
          {error
            ? <p id="payg-price-error" role="alert" className="mt-2 text-xs text-red-600">{error}</p>
            : <p id="payg-price-hint" className="mt-2 text-xs text-muted-foreground">Em euros, com cêntimos: por exemplo 12,50.</p>}
        </>
      )}
      <Dialog open={confirming !== null} onOpenChange={(open) => { if (!open && !save.isPending) setConfirming(null) }}>
        <DialogContent>
          {confirming !== null && (
            <>
              <DialogHeader>
                <DialogTitle>Alterar o preço avulso</DialogTitle>
                <DialogDescription>
                  {current === null
                    ? `Uma hora avulsa passa a custar ${formatCurrency(Number(confirming))} em todas as salas.`
                    : `Uma hora avulsa passa de ${formatCurrency(current)} para ${formatCurrency(Number(confirming))} em todas as salas.`}
                  {' '}Vale para as reservas feitas a partir de agora. As reservas já feitas e os packs já comprados ficam como estão.
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setConfirming(null)} disabled={save.isPending}>Cancelar</Button>
                <Button onClick={() => save.mutate(confirming)} disabled={save.isPending}>
                  {save.isPending ? 'A guardar…' : 'Confirmar o novo preço'}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </section>
  )
}
