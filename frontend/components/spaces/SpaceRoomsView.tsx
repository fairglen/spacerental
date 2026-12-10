'use client'
import { useEffect, useRef, useState } from 'react'
import dynamic from 'next/dynamic'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { spacesApi } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'
import { availabilityQueryKey, availabilitySpan } from '@/lib/availabilitySpan'
import { useCalendarView } from '@/lib/hooks/useCalendarView'
import { useHashAnchor } from '@/lib/hooks/useHashAnchor'
import { ROOMS_ANCHOR } from '@/lib/navigation'
import { RoomCard } from '@/components/spaces/RoomCard'
import { WhereWeAre } from '@/components/spaces/WhereWeAre'
import { PhotoMosaic } from '@/components/spaces/PhotoMosaic'
import { ContactNote } from '@/components/booking/ContactNote'
import { PaymentNotice, paymentOutcomeOf, type PaymentOutcome } from '@/components/booking/PaymentNotice'
import { parseSlotParams } from '@/lib/bookingDeepLink'
import { useLocale, useT } from '@/lib/i18n'
import { amenityLabel, spaceDescription } from '@/lib/spaceText'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import type { Room } from '@/types'

// A component, not an inline element: next/dynamic renders `loading` as one,
// so it may read the locale (B65).
function CalendarLoading() {
  const t = useT()
  return (
    <p role="status" className="mb-3 text-sm text-muted-foreground bg-background rounded-lg px-3 py-2">
      {t('spaces.calendar_loading')}
    </p>
  )
}

// The calendar and what it drags in (react-big-calendar, lodash, react-overlays,
// its date-fns localizer — ~62 KB gzipped) load only once a room is picked
// (P1.3); the rooms page paints without them. Client only: the view it opens
// on is chosen from the viewport (useCalendarView).
// D26: the modal's graph — the Dialog primitive, date-fns, the payment plan,
// the booking errors — arrives on the first selection (warmed on the first
// hover or touch of the calendar), not with the page: /spaces's JS budget.
const BookingModal = dynamic(() => import('@/components/booking/BookingModal').then((m) => m.BookingModal), { ssr: false })
const warmBookingModal = () => { void import('@/components/booking/BookingModal') }

const BookingCalendar = dynamic(() => import('@/components/booking/BookingCalendar').then((m) => m.BookingCalendar), {
  ssr: false,
  loading: CalendarLoading,
})

export function SpaceRoomsSkeleton() {
  return (
    <div className="min-h-screen bg-background p-8" data-testid="page-skeleton">
      <Skeleton className="h-8 w-64 mb-4" />
      <Skeleton className="h-4 w-48 mb-8" />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-64 w-full rounded-xl" />)}
      </div>
    </div>
  )
}

/**
 * A space's rooms and booking calendar — the body of `/spaces/[id]`, and of
 * `/spaces` itself while there is only one space (C11).
 *
 * `?room=<id>` preselects a room and opens its calendar, which is how a room
 * card on the landing page lands here. It works on either URL.
 */
export function SpaceRoomsView({ spaceId }: { spaceId: string }) {
  const t = useT()
  const [locale] = useLocale()
  const [selectedRoom, setSelectedRoom] = useState<Room | null>(null)
  const [bookingStart, setBookingStart] = useState<Date | null>(null)
  const [bookingEnd, setBookingEnd] = useState<Date | null>(null)
  const [calendarRoom, setCalendarRoom] = useState<Room | null>(null)
  // K02: the slot the customer left to buy a pack, and how Checkout ended.
  // Read once from the URL, then the query is stripped so a reload does not
  // repeat the notice or reopen the modal (`?room=` stays, as before).
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [reopen, setReopen] = useState<{ start: Date; end: Date } | null>(null)
  const [paymentNotice, setPaymentNotice] = useState<PaymentOutcome | null>(null)
  // A paid-for pack the bank may not show yet (review on #69): the modal
  // waits for it before the slot can be confirmed. Cleared when the modal
  // closes; a slot opened meanwhile waits too, which is right — the pack was
  // bought for it.
  const [awaitingPurchase, setAwaitingPurchase] = useState(false)
  const requestedRoomId = searchParams.get('room')
  // Keyed on the query string, not the params object: one pass per URL. The
  // router rides in a ref so the effect does not depend on its identity.
  const query = searchParams.toString()
  const routerRef = useRef(router)
  routerRef.current = router
  useEffect(() => {
    const params = new URLSearchParams(query)
    const outcome = paymentOutcomeOf(params.get('pagamento'))
    const slot = parseSlotParams(params.get('start'), params.get('end'))
    if (!outcome && !slot) return
    if (outcome) setPaymentNotice(outcome)
    if (outcome === 'sucesso' && slot) setAwaitingPurchase(true)
    if (slot) {
      setReopen((current) =>
        current && current.start.getTime() === slot.start.getTime() && current.end.getTime() === slot.end.getTime() ? current : slot,
      )
    }
    const room = params.get('room')
    routerRef.current.replace(room ? `${pathname}?room=${encodeURIComponent(room)}` : pathname, { scroll: false })
  }, [query, pathname])

  const { data, isLoading } = useQuery({
    queryKey: queryKeys.space(spaceId),
    queryFn: () => spacesApi.get(spaceId),
  })

  // The calendar's chunk is fetched right after the rooms paint (P1.4), so a
  // deep-linked room, or the first click, finds it already there instead of
  // paying for it after the first paint.
  useEffect(() => {
    void import('@/components/booking/BookingCalendar')
  }, [])
  // And its first availability request goes out the moment a room is picked,
  // under the key the calendar reads, so it does not wait for the module.
  const queryClient = useQueryClient()
  const [calendarView] = useCalendarView()
  useEffect(() => {
    if (!calendarRoom) return
    const span = availabilitySpan(reopen?.start ?? new Date(), calendarView)
    if (!span) return
    const roomId = calendarRoom.id
    void queryClient.prefetchQuery({
      queryKey: availabilityQueryKey(roomId, span),
      queryFn: () => spacesApi.getAvailabilityRange(roomId, span.from, span.to),
    })
  }, [calendarRoom, calendarView, queryClient, reopen])

  const handleBook = (room: Room) => setCalendarRoom(room)

  // Applied once, when the rooms first arrive: after that the customer's own
  // clicks decide. An id that is not one of this space's active rooms (stale
  // link, typo, a room since deactivated) is ignored without comment — the
  // page is still perfectly usable, so there is nothing to report.
  const deepLinkApplied = useRef(false)
  useEffect(() => {
    if (deepLinkApplied.current || !data) return
    deepLinkApplied.current = true
    const requested = data.rooms.find((r) => r.id === requestedRoomId && r.is_active)
    if (requested) setCalendarRoom(requested)
  }, [data, requestedRoomId])

  // The calendar mounts below the fold, so without this "Reservar Esta Sala"
  // looked like it did nothing (B27). Bring the section on screen and move
  // focus to its heading so keyboard/screen-reader users land there too.
  const calendarSectionRef = useRef<HTMLDivElement>(null)
  const calendarHeadingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (!calendarRoom) return
    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    calendarSectionRef.current?.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' })
    calendarHeadingRef.current?.focus({ preventScroll: true })
  }, [calendarRoom])
  // U07: "Salas" in the menu is `/spaces#salas`. The heading it names only
  // exists once the rooms have loaded, after the browser and the router have
  // done their one hash scroll — so the page lands on it itself. Not with
  // `?room=`: that link is about one room's calendar, further down.
  useHashAnchor(ROOMS_ANCHOR, !isLoading && !requestedRoomId)
  const handleSlotSelect = (start: Date, end: Date) => {
    setSelectedRoom(calendarRoom)
    setBookingStart(start)
    setBookingEnd(end)
  }

  if (isLoading) return <SpaceRoomsSkeleton />

  const { space, rooms, contact } = data ?? { space: null, rooms: [], contact: null }
  const description = space ? spaceDescription(space, locale) : null

  return (
    <>
      <main className="min-h-screen bg-background">
        <div className="bg-white border-b border-border py-10">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <h1 className="text-3xl font-bold text-foreground">{space?.name}</h1>
            {/* U04: the operator's paragraphs keep their line breaks; the
                English text when the page is read in English. */}
            {description && <p className="mt-3 text-muted-foreground max-w-2xl whitespace-pre-line">{description}</p>}
            <div className="flex flex-wrap gap-2 mt-3">
              {space?.amenities.map((a) => <Badge key={a} variant="secondary">{amenityLabel(a, locale)}</Badge>)}
            </div>
            {/* Where it is, how to reach it and when it is open (V06). */}
            {space && <WhereWeAre space={space} rooms={rooms} contact={contact} className="mt-6" />}
          </div>
        </div>
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-10">
          {paymentNotice && <PaymentNotice outcome={paymentNotice} context="booking" onClose={() => setPaymentNotice(null)} />}
          {/* scroll-mt-20: 64px of sticky bar and a little air (U07). Focusable
              so that arriving on the hash also moves the reading position and
              the next Tab; no ring — on a direct load the browser would draw
              it for everyone, and a heading is not a control. */}
          <h2 id={ROOMS_ANCHOR} tabIndex={-1} className="text-xl font-semibold text-foreground mb-6 scroll-mt-20 outline-hidden">{t('spaceCards.rooms_title')}</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mb-10">
            {rooms.filter((r) => r.is_active).map((room) => (
              <RoomCard key={room.id} room={room} onBook={handleBook} selected={calendarRoom?.id === room.id} />
            ))}
          </div>
          {calendarRoom && (
            <div ref={calendarSectionRef} className="bg-white rounded-xl border border-border p-6 scroll-mt-20">
              {/* The room being booked, across the content width (V01): a
                  mosaic on wide screens, the carousel below; the same
                  placeholder the card carries, at the mosaic's size, when
                  there are no photos. */}
              <PhotoMosaic
                photos={calendarRoom.photos ?? []}
                label={calendarRoom.name}
                className="mb-6"
                placeholder={
                  <div
                    data-testid="photo-placeholder"
                    className="mb-6 flex aspect-2/1 w-full items-center justify-center rounded-xl text-5xl"
                    style={{ backgroundColor: calendarRoom.color + '33' }}
                    aria-hidden="true"
                  >
                    🛋️
                  </div>
                }
              />
              <h3 ref={calendarHeadingRef} tabIndex={-1} className="text-lg font-semibold text-foreground mb-2 outline-hidden focus-visible:ring-2 focus-visible:ring-primary rounded">
                {t('spaces.availability_heading', { room: calendarRoom.name })}
              </h3>
              <p data-testid="calendar-help" className="text-sm text-muted-foreground mb-3">
                {t('spaces.calendar_help')}
              </p>
              <ContactNote roomName={calendarRoom.name} className="mb-4" />
              <div onPointerEnter={warmBookingModal} onTouchStart={warmBookingModal}>
                <BookingCalendar
                  room={calendarRoom}
                  onSlotSelect={handleSlotSelect}
                  initialDate={reopen?.start}
                  reopen={reopen}
                  onReopenDone={() => setReopen(null)}
                />
              </div>
            </div>
          )}
        </div>
      </main>
      {selectedRoom && (
        <BookingModal
          room={selectedRoom}
          start={bookingStart}
          end={bookingEnd}
          awaitingPurchase={awaitingPurchase}
          onClose={() => { setSelectedRoom(null); setBookingStart(null); setBookingEnd(null); setAwaitingPurchase(false) }}
        />
      )}
    </>
  )
}
