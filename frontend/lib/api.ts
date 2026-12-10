import axios, { type AxiosInstance } from 'axios'
import { publicApiUrl } from '@/lib/backendProxy'
import { getLocale } from '@/lib/i18n/locale'
import { sessionRevoked } from '@/lib/sessionRevoked'
import type {
  Space, Room, Booking, Package, UserPackagePurchase, Photo,
  AvailabilitySlot, AvailabilityRule, AdminStats, Membership, User,
  BookingCheckout, PackagePurchaseCheckout, RecurrenceWithBookings, PaginatedBookings,
  SupportRequestBody, SupportRequestReceipt, SupportRequestRow, PaginatedSupportRequests, VisitRequestBody,
  OrgUser, OrgUserDetail, PaginatedOrgUsers, AdminPurchase, ComplimentaryHoursBody,
  RoomBlock, AdminBookingPatch, PackageBalance, MyPackages, SupportStatus,
  AdminAction, PaginatedActions, AuditFilters, AdminSpaceDetail, AdminRoomDetail,
  AdminBookingDetail, AdminPackageDetail, AdminUserCreateBody, AdminUserPatch, AnonymisedUser,
  PaginatedPurchases, AdminPurchaseDetail, PurchaseFilters, SupportRequestDetail,
  OrganizationSettings, OrganizationSettingsPatch, PublicContact, EmailStatus, EmailTestResult,
  BillingDetails, BillingPeriod, BillingSummary, BillingStatement, InvoicedFilter,
  Invoice, InvoiceFilters, InvoiceCreateBody, InvoiceUpdateBody, MyInvoice,
  CustomerPin, AdminAccess, AccessEvent, AccessReport, BookingAccess, Pricing,
} from '@/types'

// Relative by default (/backend/api/v1): the browser calls the API through
// this site's own origin, which next.config.js proxies to the backend (D20),
// so whatever address the page was opened at — localhost, a LAN IP, an ngrok
// domain — is the one the API is reached at. Server-side code never uses
// this value: lib/auth.ts and lib/landing.ts resolve INTERNAL_API_URL.
export const baseURL = publicApiUrl()

/**
 * U09: the API writes what it sends the customer — the booking confirmation
 * and cancellation emails — in the language of the UI. The server stores no
 * language, so every request states it: `Accept-Language` is the UI locale,
 * read as the request goes out (the switcher may change it between two calls).
 * Imported from `i18n/locale`, not `@/lib/i18n`: that index carries the React
 * hooks, and this module is in every page's graph.
 */
function withUiLocale<T extends AxiosInstance>(instance: T): T {
  instance.interceptors.request.use((config) => {
    config.headers.set('Accept-Language', getLocale())
    return config
  })
  return instance
}

export const apiClient = withUiLocale(axios.create({ baseURL }))

export function createAuthenticatedApi(accessToken: string | null | undefined) {
  const instance = withUiLocale(axios.create({ baseURL }))
  if (accessToken) {
    instance.defaults.headers.common['Authorization'] = `Bearer ${accessToken}`
  }
  return instance
}

/**
 * For the signed-in areas (`useApi`): a token the backend no longer accepts
 * ends the NextAuth session as well, instead of leaving a signed-in shell
 * whose every call fails (review on #65). Public pages keep their own 401
 * handling — the pack button offers "Entrar e continuar a compra" so the
 * chosen pack survives re-authentication (B14).
 */
export function withSessionRevocation(instance: Api): Api {
  if (!instance.defaults.headers.common['Authorization']) return instance
  instance.interceptors.response.use(
    (response) => response,
    (error: unknown) => {
      if (axios.isAxiosError(error) && error.response?.status === 401) sessionRevoked()
      return Promise.reject(error)
    },
  )
  return instance
}

export type Api = ReturnType<typeof createAuthenticatedApi>

// ─── Decimal normalization ───────────────────────────────────────────────
// Pydantic v2 serializes Decimal as a JSON string. Our TS types declare these
// fields as number, so we coerce here at the boundary. Keep the list explicit
// — no deep walker.

export const DECIMAL_FIELDS = {
  space: ['latitude', 'longitude'],
  room: ['hourly_rate'],
  booking: ['total_amount', 'duration_hours', 'package_hours_used', 'hourly_rate'],
  pkg: ['price'],
  purchase: ['hours_total', 'hours_used', 'hours_remaining'],
} as const

function num(v: unknown): number {
  if (v === null || v === undefined) return 0
  return typeof v === 'number' ? v : Number(v)
}

// Unlike money, a coordinate has no zero default: a missing one stays null so
// a space without a location is not drawn in the Gulf of Guinea.
function numOrNull(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : null
}

function normSpace<T extends { latitude?: unknown; longitude?: unknown; rooms?: Room[]; photos?: Photo[] }>(s: T): T {
  return {
    ...s,
    latitude: numOrNull(s.latitude),
    longitude: numOrNull(s.longitude),
    photos: s.photos ?? [],
    ...(s.rooms ? { rooms: s.rooms.map(normRoom) } : {}),
  } as T
}

function normRoom<T extends { hourly_rate?: unknown; photos?: Photo[] }>(r: T): T {
  return { ...r, hourly_rate: num(r.hourly_rate), photos: r.photos ?? [] } as T
}

function normBooking<T extends Booking>(b: T): T {
  return {
    ...b,
    total_amount: num(b.total_amount),
    duration_hours: num(b.duration_hours),
    package_hours_used: num(b.package_hours_used),
    // U05: null stays null — a booking older than the column has no price of
    // its own, and 0 would read as "free".
    ...(b.hourly_rate !== undefined ? { hourly_rate: numOrNull(b.hourly_rate) } : {}),
    package_debits: b.package_debits?.map((d) => ({ ...d, hours: num(d.hours) })),
    room: b.room ? normRoom(b.room) : b.room,
  }
}

function normPricing(p: { hourly_rate?: unknown; currency: string; room_rates?: unknown[] }): Pricing {
  return { hourly_rate: numOrNull(p.hourly_rate), currency: p.currency, room_rates: (p.room_rates ?? []).map(num) }
}

function normBalance(b: PackageBalance): PackageBalance {
  return {
    hours_available: num(b.hours_available),
    hours_expiring_next: b.hours_expiring_next
      ? { ...b.hours_expiring_next, hours: num(b.hours_expiring_next.hours) }
      : null,
  }
}

function normPackage<T extends { price?: unknown }>(p: T): T {
  return { ...p, price: num(p.price) } as T
}

function normPurchase<T extends UserPackagePurchase>(p: T): T {
  return {
    ...p,
    hours_total: num(p.hours_total),
    hours_used: num(p.hours_used),
    hours_remaining: num(p.hours_remaining),
    amount_paid: num(p.amount_paid),
    package: p.package ? normPackage(p.package) : p.package,
  }
}

// ─── Auth ────────────────────────────────────────────────────────────────

export type RegisterResponse = {
  access_token: string
  token_type: string
  user: User
  role: string
}

export const authApi = {
  getMemberships: (api: Api) =>
    api.get<{ memberships: Membership[] }>('/auth/memberships').then(r => r.data.memberships),

  enroll: (api: Api) =>
    api.post<{ membership: Pick<Membership, 'org_id' | 'role'> }>('/auth/enroll')
      .then(r => r.data.membership),

  // Billing details (I04): the caller's own NIF, billing name and address.
  getBilling: (api: Api): Promise<BillingDetails> =>
    api.get<{ billing: BillingDetails }>('/auth/me/billing').then(r => r.data.billing),

  updateBilling: (body: BillingDetails, api: Api): Promise<BillingDetails> =>
    api.put<{ billing: BillingDetails }>('/auth/me/billing', body).then(r => r.data.billing),

  register: (data: { email: string; password: string; name: string }) =>
    apiClient.post<RegisterResponse>('/auth/register', data).then(r => r.data),

  registerOperator: (data: { email: string; password: string; name: string }) =>
    apiClient.post<RegisterResponse>('/auth/register/operator', data).then(r => r.data),

  // Password reset (G03). The request always answers 202 with the same
  // neutral sentence, whether or not the email exists; the page shows it.
  requestPasswordReset: (email: string) =>
    apiClient.post<{ detail: string }>('/auth/password-reset/request', { email }).then(r => r.data.detail),

  // 400 for an unknown, used or expired token — the page offers a new request.
  confirmPasswordReset: (token: string, password: string) =>
    apiClient.post<{ detail: string }>('/auth/password-reset/confirm', { token, password }).then(r => r.data.detail),
}

// ─── Public ──────────────────────────────────────────────────────────────

export const spacesApi = {
  list: (api = apiClient) =>
    api.get<{ spaces: Space[] }>('/spaces').then(r => r.data.spaces.map(normSpace)),

  // `contact` (G04): the organisation's public contact when the owner set
  // one; the customer-facing block falls back to `lib/contact.ts` otherwise.
  get: (id: string, api = apiClient): Promise<{ space: Space; rooms: Room[]; contact?: PublicContact }> =>
    api.get<{ space: Space; rooms: Room[]; contact?: PublicContact }>(`/spaces/${id}`).then(r => ({
      space: normSpace(r.data.space),
      rooms: (r.data.rooms ?? []).map(normRoom),
      contact: { email: r.data.contact?.email ?? null, phone: r.data.contact?.phone ?? null },
    })),

  // P1.2: the landing's one composite read — the detail plus the organisation's
  // active packs (`?include=packages`) — so the server renders both from a
  // single request instead of the three-deep chain the browser used to walk.
  getWithPackages: (
    id: string,
    api = apiClient,
  ): Promise<{ space: Space; rooms: Room[]; contact?: PublicContact; packages: Package[] }> =>
    api
      .get<{ space: Space; rooms: Room[]; contact?: PublicContact; packages?: Package[] }>(`/spaces/${id}`, { params: { include: 'packages' } })
      .then(r => ({
        space: normSpace(r.data.space),
        rooms: (r.data.rooms ?? []).map(normRoom),
        contact: { email: r.data.contact?.email ?? null, phone: r.data.contact?.phone ?? null },
        packages: (r.data.packages ?? []).map(normPackage),
      })),

  getAvailability: (roomId: string, date: string, api = apiClient) =>
    api.get<{ slots: AvailabilitySlot[] }>(`/rooms/${roomId}/availability`, { params: { date } })
      .then(r => r.data.slots),

  // P1.4: every slot of `from`..`to` (inclusive, at most 14 days) in one
  // request — the week view used to make seven.
  getAvailabilityRange: (roomId: string, from: string, to: string, api = apiClient) =>
    api.get<{ slots: AvailabilitySlot[] }>(`/rooms/${roomId}/availability`, { params: { from, to } })
      .then(r => r.data.slots),
}

// ─── User (auth required) ────────────────────────────────────────────────

export const bookingsApi = {
  listMine: (api: Api) =>
    api.get<{ bookings: Booking[] }>('/bookings/me').then(r => r.data.bookings.map(normBooking)),

  // An `hourly` booking comes back `pending` with a Stripe Checkout URL — it is
  // the webhook, not this response, that confirms it. A `package` booking is
  // paid from prepaid hours, so it is already `confirmed` and `checkout_url` is
  // null. `mixed` (C13) asks for "my pack first, money for the rest": the
  // server computes the split, and may answer with a plain `package` or
  // `hourly` booking if that is what the balance makes it.
  create: (
    data: {
      room_id: string
      start_time: string
      end_time: string
      notes?: string
      payment_method?: 'hourly' | 'package' | 'mixed'
    },
    api: Api,
  ) =>
    api.post<BookingCheckout>('/bookings', data).then(r => ({
      booking: normBooking(r.data.booking),
      checkout_url: r.data.checkout_url ?? null,
    })),

  cancel: (id: string, api: Api) =>
    api.delete(`/bookings/${id}`),

  // "Pagar agora" (C03): a fresh Checkout URL for an unpaid or expired hold.
  // Same wrapped shape as create; the backend never creates a second booking.
  checkout: (id: string, api: Api) =>
    api.post<BookingCheckout>(`/bookings/${id}/checkout`).then(r => ({
      booking: normBooking(r.data.booking),
      checkout_url: r.data.checkout_url ?? null,
    })),
}

// Smart-lock access (L01): the customer's own door PIN.
export const accessApi = {
  getMine: (api: Api): Promise<CustomerPin> =>
    api.get<{ access: CustomerPin }>('/access/me').then(r => r.data.access),

  rotate: (api: Api): Promise<CustomerPin> =>
    api.post<{ access: CustomerPin }>('/access/me/rotate').then(r => r.data.access),

  // L02: the customer's own door history.
  history: (api: Api): Promise<AccessEvent[]> =>
    api.get<{ events: AccessEvent[] }>('/access/me/history').then(r => r.data.events),
}

export const recurrencesApi = {
  // Same all-or-nothing create as bookingsApi.create, but for a weekly series.
  // No checkout_url in the response — see RecurrenceWithBookings.
  create: (
    data: {
      room_id: string
      start_time: string
      end_time: string
      until_date: string
      frequency?: 'weekly'
      notes?: string
    },
    api: Api,
  ) =>
    api.post<RecurrenceWithBookings>('/recurrences', data).then(r => ({
      recurrence: r.data.recurrence,
      bookings: r.data.bookings.map(normBooking),
    })),
}

export const packagesApi = {
  list: (orgId: string, api = apiClient) =>
    api.get<{ packages: Package[] }>('/packages', { params: { org_id: orgId } })
      .then(r => r.data.packages.map(normPackage)),

  listMine: (api: Api) =>
    api.get<{ purchases: UserPackagePurchase[] }>('/packages/me').then(r => r.data.purchases.map(normPurchase)),

  // H02: the purchases AND the bank they form, for the packs page. Only
  // active packs unless `includePending` (B68): then the ones whose Checkout
  // is still open come too, each with its `checkout_url` to resume.
  myPackages: (api: Api, opts: { includePending?: boolean } = {}): Promise<MyPackages> =>
    (opts.includePending ? api.get<MyPackages>('/packages/me', { params: { include: 'pending' } }) : api.get<MyPackages>('/packages/me')).then(r => ({
      purchases: r.data.purchases.map(normPurchase),
      balance: normBalance(r.data.balance),
    })),

  // B68: "Cancelar" on a pending purchase — the caller's own, pending only.
  cancelPurchase: (purchaseId: string, api: Api): Promise<UserPackagePurchase> =>
    api.post<{ purchase: UserPackagePurchase }>(`/packages/purchases/${purchaseId}/cancel`).then(r => normPurchase(r.data.purchase)),

  // K02: `returnTo` is the relative path Checkout comes back to (the booking
  // page with its slot) instead of the dashboard.
  purchase: (packageId: string, orgId: string, api: Api, returnTo?: string) =>
    api.post<PackagePurchaseCheckout>(`/packages/${packageId}/purchase`, returnTo ? { org_id: orgId, return_to: returnTo } : { org_id: orgId })
      .then(r => ({
        purchase: normPurchase(r.data.purchase),
        checkout_url: r.data.checkout_url,
      })),
}

// ─── Support (C17) ───────────────────────────────────────────────────────

export const supportApi = {
  // Works signed out (apiClient) and signed in (an authenticated instance,
  // which is what attaches the customer's identity and their booking).
  create: (body: SupportRequestBody, api: Api = apiClient) =>
    api.post<{ request: SupportRequestReceipt }>('/support/requests', body).then(r => r.data.request),
  // U08: "Agendar visita" — the same receipt, never the answers.
  createVisit: (body: VisitRequestBody, api: Api = apiClient) =>
    api.post<{ request: SupportRequestReceipt }>('/support/visit-requests', body).then(r => r.data.request),
}

// ─── Admin ───────────────────────────────────────────────────────────────

export type PhotoOwner = 'rooms' | 'spaces'
type PhotoOwnerResponse = { room?: Room; space?: Space }

function photosOf(kind: PhotoOwner, data: PhotoOwnerResponse): Photo[] {
  return (kind === 'rooms' ? data.room?.photos : data.space?.photos) ?? []
}

// Which entities have a `/history` (G01), and the path segment each lives under.
export type HistoryEntity = 'spaces' | 'rooms' | 'bookings' | 'users' | 'packages' | 'purchases' | 'support'
const HISTORY_PATH: Record<HistoryEntity, string> = {
  spaces: 'spaces', rooms: 'rooms', bookings: 'bookings', users: 'users', packages: 'packages',
  purchases: 'purchases', support: 'support/requests',
}

/**
 * The multipart body of an invoice record (I05): every field as a form
 * entry, `transaction_ids[]` repeated, booleans as `true`/`false`, the PDF
 * as a file; `undefined`/`null` fields are left out so the API keeps them.
 */
export function invoiceForm(body: InvoiceCreateBody | InvoiceUpdateBody): FormData {
  const form = new FormData()
  for (const [key, value] of Object.entries(body)) {
    if (value === undefined || value === null) continue
    if (Array.isArray(value)) value.forEach((v) => form.append(key, v))
    else if (typeof value === 'boolean') form.append(key, value ? 'true' : 'false')
    else form.append(key, value)
  }
  return form
}

// The customer's invoices (I07): records of faturas issued to them, and the PDF.
export const invoicesApi = {
  listMine: (api: Api): Promise<MyInvoice[]> =>
    api.get<{ invoices: MyInvoice[] }>('/invoices/me').then(r => r.data.invoices),
  downloadPdf: (id: string, api: Api): Promise<Blob> =>
    api.get<Blob>(`/invoices/${id}/pdf`, { responseType: 'blob' }).then(r => r.data),
}

export const adminApi = {
  getDashboard: (api: Api) =>
    api.get<AdminStats>('/admin/dashboard').then(r => r.data),

  getSpaces: (api: Api) =>
    api.get<{ spaces: Space[] }>('/admin/spaces').then(r =>
      r.data.spaces.map(s => normSpace({ ...s, rooms: s.rooms ?? [] })),
    ),

  createSpace: (data: Partial<Space>, api: Api) =>
    api.post<{ space: Space }>('/admin/spaces', data).then(r => normSpace(r.data.space)),

  updateSpace: (id: string, data: Partial<Space>, api: Api) =>
    api.put<{ space: Space }>(`/admin/spaces/${id}`, data).then(r => normSpace(r.data.space)),

  createRoom: (spaceId: string, data: Partial<Room>, api: Api) =>
    api.post<{ room: Room }>(`/admin/spaces/${spaceId}/rooms`, data).then(r => normRoom(r.data.room)),

  updateRoom: (id: string, data: Partial<Room>, api: Api) =>
    api.put<{ room: Room }>(`/admin/rooms/${id}`, data).then(r => normRoom(r.data.room)),

  // Response carries pagination metadata (total/page/page_size) alongside the
  // page of bookings — see backend/app/routers/admin.py::admin_list_bookings.
  // page/page_size default to 1/20 server-side when omitted, so passing {} keeps
  // today's behavior for callers that don't care about paging.
  getBookings: (params: Record<string, string | number>, api: Api): Promise<PaginatedBookings> =>
    api.get<PaginatedBookings>('/admin/bookings', {
      // Merge with instance defaults (e.g. org_id injected by useApi).
      params: { ...(api.defaults.params || {}), ...params },
    }).then(r => ({ ...r.data, bookings: r.data.bookings.map(normBooking) })),

  updateBooking: (id: string, status: string, api: Api) =>
    api.put<{ booking: Booking }>(`/admin/bookings/${id}`, { status }).then(r => normBooking(r.data.booking)),

  // ── Booking management (A01) ──────────────────────────────────────────
  // A move answers with `hours` (before/after): a duration change moves no
  // money, the operator settles it; the calendar shows both numbers.
  updateBookingDetails: (
    id: string,
    body: AdminBookingPatch,
    api: Api,
  ): Promise<{
    booking: Booking
    hours?: { before: number; after: number; uncovered: number }
    credit?: { id: string; hours: number; expires_at: string }
  }> =>
    api.put<{
      booking: Booking
      hours?: { before: string; after: string; uncovered?: string }
      credit?: { id: string; hours: string; expires_at: string }
    }>(`/admin/bookings/${id}`, body)
      .then(r => ({
        booking: normBooking(r.data.booking),
        // H03: `uncovered` = hours of a longer booking the customer's bank could not give.
        hours: r.data.hours
          ? { before: num(r.data.hours.before), after: num(r.data.hours.after), uncovered: num(r.data.hours.uncovered ?? '0') }
          : undefined,
        // K01: the hour credit a cancellation created, when it did.
        credit: r.data.credit ? { id: r.data.credit.id, hours: num(r.data.credit.hours), expires_at: r.data.credit.expires_at } : undefined,
      })),

  createManualBooking: (
    body: { user_id: string; room_id: string; start_time: string; end_time: string; admin_note?: string; notes?: string },
    api: Api,
  ) => api.post<{ booking: Booking }>('/admin/bookings', body).then(r => normBooking(r.data.booking)),

  markBookingPaid: (id: string, reason: string, api: Api) =>
    api.post<{ booking: Booking }>(`/admin/bookings/${id}/mark-paid`, { reason }).then(r => normBooking(r.data.booking)),

  // P1.4: the calendar's one read — every booking and block of the org's
  // rooms (or one space's) overlapping [from, to), at most 14 days.
  getCalendar: (params: { from: string; to: string; space_id?: string }, api: Api): Promise<{ bookings: Booking[]; blocks: RoomBlock[] }> =>
    api.get<{ bookings: Booking[]; blocks: RoomBlock[] }>('/admin/calendar', {
      params: { ...(api.defaults.params || {}), ...params },
    }).then(r => ({ bookings: r.data.bookings.map(normBooking), blocks: r.data.blocks })),

  // ── Blocked time (A02) ────────────────────────────────────────────────
  getBlocks: (roomId: string, params: { from?: string; to?: string }, api: Api) =>
    api.get<{ blocks: RoomBlock[] }>(`/admin/rooms/${roomId}/blocks`, { params }).then(r => r.data.blocks),

  createBlock: (roomId: string, body: { start_time: string; end_time: string; reason: string }, api: Api) =>
    api.post<{ block: RoomBlock }>(`/admin/rooms/${roomId}/blocks`, body).then(r => r.data.block),

  updateBlock: (roomId: string, blockId: string, body: Partial<{ start_time: string; end_time: string; reason: string }>, api: Api) =>
    api.put<{ block: RoomBlock }>(`/admin/rooms/${roomId}/blocks/${blockId}`, body).then(r => r.data.block),

  deleteBlock: (roomId: string, blockId: string, api: Api) =>
    api.delete(`/admin/rooms/${roomId}/blocks/${blockId}`).then(() => undefined),

  // ── Users (A05) ──────────────────────────────────────────────────────
  // The org's members, searchable (`q`) and paged; the calendar's customer
  // picker uses the same call with a short page.
  getUsers: (params: { q?: string; page?: number; page_size?: number; role?: string; disabled?: string; sort?: string }, api: Api): Promise<PaginatedOrgUsers> =>
    api.get<PaginatedOrgUsers>('/admin/users', { params }).then(r => r.data),

  getUser: (id: string, api: Api): Promise<OrgUserDetail> =>
    api.get<OrgUserDetail>(`/admin/users/${id}`).then(r => ({
      ...r.data,
      bookings: r.data.bookings.map(normBooking),
      purchases: r.data.purchases.map(normPurchase),
      balance: normBalance(r.data.balance),
    })),

  setUserRole: (id: string, role: 'admin' | 'member', api: Api): Promise<OrgUser> =>
    api.put<{ user: OrgUser }>(`/admin/users/${id}/role`, { role }).then(r => r.data.user),

  grantHours: (id: string, body: ComplimentaryHoursBody, api: Api): Promise<AdminPurchase> =>
    api.post<{ purchase: AdminPurchase }>(`/admin/users/${id}/complimentary-hours`, body).then(r => normPurchase(r.data.purchase)),

  // "Prolongar validade" (A06): a later expiry and why.
  extendPurchase: (purchaseId: string, body: { expires_at: string; reason: string }, api: Api): Promise<AdminPurchase> =>
    api.put<{ purchase: AdminPurchase }>(`/admin/purchases/${purchaseId}/expiry`, body).then(r => normPurchase(r.data.purchase)),

  getPackages: (api: Api) =>
    api.get<{ packages: Package[] }>('/admin/packages').then(r => r.data.packages.map(normPackage)),

  createPackage: (data: Partial<Package>, api: Api) =>
    api.post<{ package: Package }>('/admin/packages', data).then(r => normPackage(r.data.package)),

  updatePackage: (id: string, data: Partial<Package>, api: Api) =>
    api.put<{ package: Package }>(`/admin/packages/${id}`, data).then(r => normPackage(r.data.package)),

  // U05: the avulso hourly price, one per organisation, next to the packs.
  getPricing: (api: Api): Promise<Pricing> =>
    api.get<{ pricing: Pricing }>('/admin/pricing').then(r => normPricing(r.data.pricing)),
  // The amount travels as a decimal string ("12.50"): money is never a float.
  updatePricing: (hourlyRate: string, api: Api): Promise<Pricing> =>
    api.put<{ pricing: Pricing }>('/admin/pricing', { hourly_rate: hourlyRate }).then(r => normPricing(r.data.pricing)),

  // ── Photos (C14/C15) ──────────────────────────────────────────────────
  // Every photo call answers with the updated room or space; the photo manager
  // only needs the new list, so that is what these return.
  uploadPhoto: (
    kind: PhotoOwner, id: string, file: File, api: Api, onProgress?: (percent: number) => void,
  ): Promise<Photo[]> => {
    const body = new FormData()
    body.append('file', file)
    return api.post<PhotoOwnerResponse>(`/admin/${kind}/${id}/images`, body, {
      onUploadProgress: (e) => { if (e.total) onProgress?.(Math.round((e.loaded / e.total) * 100)) },
    }).then(r => photosOf(kind, r.data))
  },

  deletePhoto: (kind: PhotoOwner, id: string, photoId: string, api: Api): Promise<Photo[]> =>
    api.delete<PhotoOwnerResponse>(`/admin/${kind}/${id}/images/${photoId}`).then(r => photosOf(kind, r.data)),

  // The FULL list of ids in the order wanted; the first becomes the cover.
  reorderPhotos: (kind: PhotoOwner, id: string, order: string[], api: Api): Promise<Photo[]> =>
    api.put<PhotoOwnerResponse>(`/admin/${kind}/${id}/images/order`, { order }).then(r => photosOf(kind, r.data)),

  // ── Support inbox (C19) ───────────────────────────────────────────────
  getSupportRequests: (params: Record<string, string | number>, api: Api): Promise<PaginatedSupportRequests> =>
    api.get<PaginatedSupportRequests>('/admin/support/requests', {
      params: { ...(api.defaults.params || {}), ...params },
    }).then(r => ({ ...r.data, requests: r.data.requests.map(row => ({ ...row, booking: row.booking ? normBooking(row.booking) : null })) })),

  updateSupportRequest: (id: string, status: SupportStatus, api: Api): Promise<SupportRequestRow> =>
    api.put<{ request: SupportRequestRow }>(`/admin/support/requests/${id}`, { status }).then(r => r.data.request),

  getAvailability: (roomId: string, api: Api) =>
    api.get<{ rules: AvailabilityRule[] }>(`/admin/rooms/${roomId}/availability`).then(r => r.data.rules),

  // ── Part A1 (G01–G04) ─────────────────────────────────────────────────
  // The audit trail: the org's, and one entity's. Same shape, same paging.
  getAudit: (params: AuditFilters, api: Api): Promise<PaginatedActions> =>
    api.get<PaginatedActions>('/admin/audit', { params }).then(r => r.data),
  getHistory: (entity: HistoryEntity, id: string, params: { page?: number; page_size?: number }, api: Api): Promise<PaginatedActions> =>
    api.get<PaginatedActions>(`/admin/${HISTORY_PATH[entity]}/${id}/history`, { params }).then(r => r.data),

  // Detail reads.
  getSpace: (id: string, api: Api): Promise<AdminSpaceDetail> =>
    api.get<AdminSpaceDetail>(`/admin/spaces/${id}`).then(r => ({ ...r.data, space: normSpace({ ...r.data.space, rooms: r.data.space.rooms ?? [] }) })),
  getRoom: (id: string, api: Api): Promise<AdminRoomDetail> =>
    api.get<AdminRoomDetail>(`/admin/rooms/${id}`).then(r => ({ ...r.data, room: normRoom(r.data.room), space: normSpace(r.data.space) })),
  getBooking: (id: string, api: Api): Promise<AdminBookingDetail> =>
    api.get<AdminBookingDetail>(`/admin/bookings/${id}`).then(r => ({ ...r.data, booking: normBooking(r.data.booking) })),
  getPackage: (id: string, api: Api): Promise<AdminPackageDetail> =>
    api.get<AdminPackageDetail>(`/admin/packages/${id}`).then(r => ({ ...r.data, package: normPackage(r.data.package), hours_outstanding: num(r.data.hours_outstanding) })),

  // Rooms: duplicate, copy a day's window to the whole week, one rule off.
  duplicateRoom: (id: string, api: Api) =>
    api.post<{ room: Room }>(`/admin/rooms/${id}/duplicate`).then(r => normRoom(r.data.room)),
  copyAvailabilityToAllDays: (roomId: string, dayOfWeek: number, api: Api) =>
    api.post<{ rules: AvailabilityRule[] }>(`/admin/rooms/${roomId}/availability/copy-to-all-days`, { day_of_week: dayOfWeek }).then(r => r.data.rules),
  deleteAvailabilityRule: (roomId: string, ruleId: string, api: Api) =>
    api.delete(`/admin/rooms/${roomId}/availability/${ruleId}`).then(() => undefined),

  // Hard deletes (G02): `confirm` is the entity's name or short id; the
  // backend answers 409 with `detail.blockers` when something stands in the way.
  deleteSpace: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/spaces/${id}`, { params: { confirm } }).then(() => undefined),
  deleteRoom: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/rooms/${id}`, { params: { confirm } }).then(() => undefined),
  deleteBooking: (id: string, confirm: string, reason: string | undefined, api: Api) =>
    api.delete(`/admin/bookings/${id}`, { params: { confirm, ...(reason ? { reason } : {}) } }).then(() => undefined),
  deletePackage: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/packages/${id}`, { params: { confirm } }).then(() => undefined),
  deletePurchase: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/purchases/${id}`, { params: { confirm } }).then(() => undefined),
  deleteSupportRequest: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/support/requests/${id}`, { params: { confirm } }).then(() => undefined),
  deleteUser: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/users/${id}`, { params: { confirm } }).then(() => undefined),
  removeMembership: (id: string, confirm: string, api: Api) =>
    api.delete(`/admin/users/${id}/membership`, { params: { confirm } }).then(() => undefined),
  anonymiseUser: (id: string, body: { confirm: string; reason?: string }, api: Api): Promise<AnonymisedUser> =>
    api.post<{ user: AnonymisedUser }>(`/admin/users/${id}/anonymise`, body).then(r => r.data.user),

  // Smart-lock access (L01): status and the operator actions. org_id is
  // injected into api.defaults.params by useApi, so none is passed here.
  getAccess: (id: string, api: Api): Promise<AdminAccess> =>
    api.get<{ access: AdminAccess }>(`/admin/users/${id}/access`).then(r => r.data.access),
  rotateAccess: (id: string, api: Api): Promise<AdminAccess> =>
    api.post<{ access: AdminAccess }>(`/admin/users/${id}/access/rotate`).then(r => r.data.access),
  revokeAccess: (id: string, api: Api): Promise<AdminAccess> =>
    api.post<{ access: AdminAccess }>(`/admin/users/${id}/access/revoke`).then(r => r.data.access),
  reactivateAccess: (id: string, api: Api): Promise<AdminAccess> =>
    api.post<{ access: AdminAccess }>(`/admin/users/${id}/access/reactivate`).then(r => r.data.access),
  openDoor: (spaceId: string, api: Api): Promise<{ opened: boolean }> =>
    api.post<{ opened: boolean }>(`/admin/spaces/${spaceId}/open-door`).then(r => r.data),

  // L02: the week's access verdicts and one booking's verdict.
  getAccessReport: (week: string | undefined, api: Api): Promise<AccessReport> =>
    api.get<{ report: AccessReport }>('/admin/access/report', { params: { ...(api.defaults.params || {}), ...(week ? { week } : {}) } }).then(r => r.data.report),
  getBookingAccess: (bookingId: string, api: Api): Promise<BookingAccess> =>
    api.get<{ access: BookingAccess }>(`/admin/bookings/${bookingId}/access`).then(r => r.data.access),

  // Users (G03/G04).
  createUser: (body: AdminUserCreateBody, api: Api): Promise<OrgUser> =>
    api.post<{ user: OrgUser }>('/admin/users', body).then(r => r.data.user),
  updateUser: (id: string, body: AdminUserPatch, api: Api): Promise<OrgUser> =>
    api.put<{ user: OrgUser }>(`/admin/users/${id}`, body).then(r => r.data.user),
  sendPasswordReset: (id: string, api: Api): Promise<{ sent_to: string; sent_at: string }> =>
    api.post<{ sent_to: string; sent_at: string }>(`/admin/users/${id}/password-reset`).then(r => r.data),
  setPassword: (id: string, password: string, api: Api): Promise<OrgUser> =>
    api.post<{ user: OrgUser }>(`/admin/users/${id}/set-password`, { password }).then(r => r.data.user),

  // Purchases (G04): "Banco de horas".
  getPurchases: (params: PurchaseFilters, api: Api): Promise<PaginatedPurchases> =>
    api.get<PaginatedPurchases>('/admin/purchases', { params }).then(r => ({ ...r.data, purchases: r.data.purchases.map(p => normPurchase(p)) })),
  getPurchase: (id: string, api: Api): Promise<AdminPurchaseDetail> =>
    api.get<AdminPurchaseDetail>(`/admin/purchases/${id}`).then(r => ({
      ...r.data,
      purchase: normPurchase(r.data.purchase),
      debits: r.data.debits.map(d => ({ ...d, hours: num(d.hours) })),
    })),
  adjustPurchase: (id: string, body: { hours: number; reason: string }, api: Api): Promise<AdminPurchase> =>
    api.post<{ purchase: AdminPurchase }>(`/admin/purchases/${id}/adjust`, { hours: String(body.hours), reason: body.reason }).then(r => normPurchase(r.data.purchase)),
  updatePurchase: (id: string, body: { status?: 'active' | 'cancelled'; admin_note?: string | null; reason?: string }, api: Api): Promise<AdminPurchase> =>
    api.put<{ purchase: AdminPurchase }>(`/admin/purchases/${id}`, body).then(r => normPurchase(r.data.purchase)),

  // Support (G04): the detail and the triage note.
  getSupportRequest: (id: string, api: Api): Promise<SupportRequestDetail> =>
    api.get<{ request: SupportRequestDetail }>(`/admin/support/requests/${id}`).then(r => ({ ...r.data.request, booking: r.data.request.booking ? normBooking(r.data.request.booking) : null })),
  updateSupportRequestDetail: (id: string, body: { status?: SupportStatus; admin_note?: string | null }, api: Api): Promise<SupportRequestDetail> =>
    api.put<{ request: SupportRequestDetail }>(`/admin/support/requests/${id}`, body).then(r => r.data.request),

  // Organisation (G04): admins read, the owner writes.
  getOrganization: (api: Api): Promise<OrganizationSettings> =>
    api.get<{ organization: OrganizationSettings }>('/admin/organization').then(r => r.data.organization),
  updateOrganization: (body: OrganizationSettingsPatch, api: Api): Promise<OrganizationSettings> =>
    api.put<{ organization: OrganizationSettings }>('/admin/organization', body).then(r => r.data.organization),
  // ── Billing statement and invoice records (I02/I05) ──────────────────────
  getBillingSummary: (period: BillingPeriod, api: Api): Promise<BillingSummary> =>
    api.get<{ summary: BillingSummary }>('/admin/billing/summary', { params: period }).then(r => r.data.summary),
  getBillingStatement: (params: BillingPeriod & { invoiced?: InvoicedFilter }, api: Api): Promise<BillingStatement> =>
    api.get<{ statement: BillingStatement }>('/admin/billing/statement', { params }).then(r => r.data.statement),
  // The bytes of the CSV (UTF-8 with BOM, `;`, decimal comma); the page saves them.
  downloadBillingCsv: (params: BillingPeriod & { invoiced?: InvoicedFilter }, api: Api): Promise<Blob> =>
    api.get<Blob>('/admin/billing/statement.csv', { params, responseType: 'blob' }).then(r => r.data),
  getInvoices: (params: InvoiceFilters, api: Api): Promise<Invoice[]> =>
    api.get<{ invoices: Invoice[] }>('/admin/billing/invoices', { params }).then(r => r.data.invoices),
  getInvoice: (id: string, api: Api): Promise<Invoice> =>
    api.get<{ invoice: Invoice }>(`/admin/billing/invoices/${id}`).then(r => r.data.invoice),
  // Multipart: the PDF rides with the fields (see `invoiceForm`).
  createInvoice: (body: InvoiceCreateBody, api: Api): Promise<Invoice> =>
    api.post<{ invoice: Invoice }>('/admin/billing/invoices', invoiceForm(body)).then(r => r.data.invoice),
  updateInvoice: (id: string, body: InvoiceUpdateBody, api: Api): Promise<Invoice> =>
    api.put<{ invoice: Invoice }>(`/admin/billing/invoices/${id}`, invoiceForm(body)).then(r => r.data.invoice),
  deleteInvoice: (id: string, api: Api): Promise<void> =>
    api.delete(`/admin/billing/invoices/${id}`).then(() => undefined),
  downloadInvoicePdf: (id: string, api: Api): Promise<Blob> =>
    api.get<Blob>(`/admin/billing/invoices/${id}/pdf`, { responseType: 'blob' }).then(r => r.data),
  // ── Email (B61) ─────────────────────────────────────────────────────────
  getEmailStatus: (api: Api): Promise<EmailStatus> =>
    api.get<{ email: EmailStatus }>('/admin/email/status').then(r => r.data.email),
  // No recipient: the API sends to the calling admin's own address only.
  sendTestEmail: (api: Api): Promise<EmailTestResult> =>
    api.post<EmailTestResult>('/admin/email/test').then(r => r.data),

  setAvailability: (
    roomId: string,
    rules: Array<{ day_of_week: number; open_time: string; close_time: string }>,
    api: Api,
  ) =>
    api.post<{ rules: AvailabilityRule[] }>(`/admin/rooms/${roomId}/availability`, { rules })
      .then(r => r.data.rules),
}
