// An uploaded photo (C14). URLs are absolute and ready to use; `thumb_url` is
// the 480px version for cards. Sizes are null only for a photo carried over
// from an old external `images` URL.
export type Photo = {
  id: string
  url: string
  thumb_url: string
  width: number | null
  height: number | null
}

export type Space = {
  id: string
  org_id: string
  name: string
  description: string | null
  // The description in English (U04); absent or null = show `description`.
  description_en?: string | null
  address: string
  city: string
  postal_code?: string | null
  // Both or neither (the API refuses half a point). Numbers here; the API
  // sends Decimal strings and lib/api.ts converts them at the boundary.
  latitude?: number | null
  longitude?: number | null
  // The clock the rooms' opening hours are read on (R01), an IANA name.
  timezone?: string
  images: string[]
  // In display order; the first is the cover.
  photos?: Photo[]
  amenities: string[]
  is_active: boolean
  created_at: string
  rooms?: Room[]
}

export type Room = {
  id: string
  space_id: string
  org_id: string
  name: string
  description: string | null
  capacity: number
  // What an hour in this room costs now (U05): the organisation's avulso
  // price when it has one, the room's own rate otherwise. The API decides.
  hourly_rate: number
  images: string[]
  // In display order; the first is the cover.
  photos?: Photo[]
  amenities: string[]
  color: string
  is_active: boolean
  // Present on the public space detail (V06); absent elsewhere.
  availability_rules?: OpeningWindow[]
}

// U05: the organisation's avulso (pay-as-you-go) price of one hour, edited
// in Admin → Pacotes. `hourly_rate` is null while the organisation has no
// single price: each room then still charges its own, and `room_rates` lists
// the distinct ones, lowest first.
export interface Pricing {
  hourly_rate: number | null
  currency: string
  room_rates: number[]
}

export type Booking = {
  id: string
  org_id: string
  room_id: string
  user_id: string
  start_time: string
  end_time: string
  duration_hours: number
  total_amount: number
  // U05: the price of one hour when the booking was made. A cancellation
  // credit is computed with it, whatever an hour costs today. Absent from a
  // list row when it is the room's current price (the API does not send the
  // number twice), null on a row written before the column existed: either
  // way `room.hourly_rate` is then the price to use.
  hourly_rate?: number | null
  // C03: `expired` = an unpaid hold whose deadline passed (holds no slot,
  // can be retried); `paid_unfulfilled` = money arrived late for a slot that
  // was taken meanwhile (kept visible; refunds are O02).
  status: 'pending' | 'confirmed' | 'cancelled' | 'completed' | 'expired' | 'paid_unfulfilled'
  // `mixed` (C13): part of the block came out of a pack, the rest was paid.
  // `manual` (A01): paid or arranged outside the platform; set by an operator
  // only. Customers may SEE it ("Pago no local") but never send it.
  payment_method: 'hourly' | 'package' | 'mixed' | 'manual'
  // Hours paid with pack hours: 0 for hourly, the whole duration for package,
  // in between for mixed. For hourly/mixed `total_amount` is the money charged.
  package_hours_used?: number
  // H02: which purchases those hours came from. Operator responses only;
  // present while the booking holds its hours.
  package_debits?: BookingPackageDebit[]
  notes?: string
  // Set when this booking is one occurrence of a recurring series.
  recurrence_rule_id?: string | null
  // C03: deadline of an unpaid checkout hold; null/absent when it never expires.
  hold_expires_at?: string | null
  // A01: the operator's private note. Present only in admin responses.
  admin_note?: string | null
  // Door code for a confirmed booking; null until the lock gateway issues
  // one (or when it could not). Never present for pending/cancelled rows.
  access_code?: string | null
  // P2.2: a list row carries a summary of its room (what the lists show); a
  // single booking from the create/resume/detail routes carries the whole
  // Room. Read what both have (`id`, `name`, `hourly_rate`).
  room?: Room | RoomSummary
  user?: User
  created_at: string
}

// P2.2: the room as a booking row carries it — what a list shows.
export type RoomSummary = {
  id: string
  space_id: string
  name: string
  hourly_rate: number
}

export type PaginatedBookings = {
  bookings: Booking[]
  total: number
  page: number
  page_size: number
}

export type User = {
  id: string
  email: string
  name: string
  avatar_url?: string
}

export type Package = {
  id: string
  org_id: string
  name: string
  hours: number
  price: number
  validity_days: number
  is_active: boolean
}

// K01: where the hours came from — bought, granted by the operator, or the
// paid hours of a cancelled booking.
export type PurchaseSource = 'purchase' | 'complimentary' | 'cancellation_credit'

export type UserPackagePurchase = {
  id: string
  user_id: string
  // null for a cancellation credit: hours that belong to no pack.
  package_id: string | null
  org_id: string
  hours_total: number
  hours_used: number
  hours_remaining: number
  // What was paid, at purchase time: the pack's price, or 0 for hours the
  // operator granted (A05); for a credit, what the cancelled booking cost.
  amount_paid: number
  // Hours only become spendable once Stripe confirms the payment.
  status: 'pending' | 'active' | 'cancelled'
  // B68: a pending purchase listed with `include=pending` carries the
  // Checkout page to resume; absent otherwise.
  checkout_url?: string | null
  source: PurchaseSource
  source_booking_id: string | null
  purchased_at: string
  expires_at: string
  package?: Package | null
}

// The operator's view of a purchase (A05): plus the private note.
export type AdminPurchase = UserPackagePurchase & { admin_note: string | null }

// H02: one purchase's share of a booking's pack hours.
export type BookingPackageDebit = {
  purchase_id: string
  hours: number
  package_name: string | null
  expires_at: string | null
}

// H02: the hour bank as one number — every active, unexpired hour the
// customer holds — and the slice of it that lapses first.
export type PackageBalance = {
  hours_available: number
  hours_expiring_next: { hours: number; expires_at: string } | null
}

export type MyPackages = {
  purchases: UserPackagePurchase[]
  balance: PackageBalance
}

// One member of the operator's org, as /admin/users lists them (A05).
export type OrgUser = {
  id: string
  email: string
  name: string | null
  role: 'owner' | 'admin' | 'member'
  joined_at: string
  bookings_count: number
  // Billing details (I04).
  tax_id: string | null
  billing_name: string | null
  billing_address: string | null
  // "Suspender" (G02): set while the account cannot sign in.
  disabled_at?: string | null
  created_at: string
}

export type PaginatedOrgUsers = {
  users: OrgUser[]
  total: number
  page: number
  page_size: number
}

export type OrgUserDetail = {
  user: OrgUser
  bookings: Booking[]
  purchases: AdminPurchase[]
  // The same bank the customer sees on their packs page (H02).
  balance: PackageBalance
  support_requests: SupportRequestRow[]
}

export type ComplimentaryHoursBody = {
  hours: number
  package_id: string
  reason: string
  expires_at?: string
}

// POST /bookings and POST /packages/{id}/purchase both return the created
// resource alongside the Stripe Checkout URL the user must be sent to.
// A booking paid with package hours is already `confirmed` and has nothing
// left to pay, so it comes back without a URL.
export type BookingCheckout = {
  booking: Booking
  checkout_url: string | null
}

export type RecurrenceRule = {
  id: string
  org_id: string
  room_id: string
  user_id: string
  frequency: 'weekly'
  start_time: string
  end_time: string
  until_date: string
  notes?: string | null
  is_active: boolean
  created_at: string
  updated_at: string
}

// POST /recurrences and PUT /recurrences/{id} return the rule plus every
// occurrence it expanded to. No checkout_url yet — charging a whole series
// through one Checkout Session is deferred to the Stripe follow-up (Epic 2).
export type RecurrenceWithBookings = {
  recurrence: RecurrenceRule
  bookings: Booking[]
}

export type PackagePurchaseCheckout = {
  purchase: UserPackagePurchase
  checkout_url: string
}

// Why a slot is not bookable (H01); null exactly when `available` is true.
export type SlotReason = 'past' | 'booked' | 'blocked' | 'beyond_window'

export type AvailabilitySlot = {
  start: string
  end: string
  available: boolean
  reason?: SlotReason | null
}

// A room's public opening window (V06): weekday 0 = Monday, UTC times as the
// API sends them ("08:00:00").
export type OpeningWindow = {
  day_of_week: number
  open_time: string
  close_time: string
}

export type AvailabilityRule = {
  id: string
  room_id: string
  day_of_week: number
  open_time: string
  close_time: string
  is_active: boolean
}

// The help form (C17).
export type SupportCategory = 'technical' | 'booking' | 'payment' | 'package' | 'other'

export type SupportRequestBody = {
  category: SupportCategory
  message: string
  // Required when signed out; ignored (the account's address is used) when signed in.
  contact_email?: string
  booking_id?: string
  context: {
    page_url?: string
    viewport?: string
    user_agent?: string
    app_version?: string
    timestamp?: string
  }
  // Honeypot: always empty from a real form.
  website: string
}

// "Agendar visita" (U08): a request to see the space, sent through the help
// form's endpoint family and stored as an inbox row.
export type VisitDay = 'monday' | 'tuesday' | 'wednesday' | 'thursday' | 'friday' | 'saturday' | 'sunday'
export type VisitTime = 'morning' | 'afternoon' | 'evening'

export type VisitRequestBody = {
  name: string
  // Ignored (the account's address is used) when signed in, as on the help form.
  email: string
  phone: string
  profession: string
  preferred_days: VisitDay[]
  preferred_times: VisitTime[]
  message: string
  consent: true
  // The language the page is shown in: the confirmation email is written in it.
  locale: 'pt' | 'en'
  context: SupportRequestBody['context']
  // Honeypot: always empty from a real form.
  website: string
}

// What a visit request leaves in its inbox row's `context` (U08).
export type VisitAnswers = {
  name: string
  phone: string
  profession: string
  preferred_days: VisitDay[]
  preferred_times: VisitTime[]
  message: string
  locale: 'pt' | 'en'
  consent_at: string
}

// Triage (C19, G04): `in_progress` means someone is on it.
export type SupportStatus = 'new' | 'in_progress' | 'closed'

// What the sender gets back: a reference to quote, never the message.
export type SupportRequestReceipt = {
  id: string
  reference: string
  status: SupportStatus
  created_at: string
}

// One inbox row for the operator (C19).
export type SupportRequestRow = {
  id: string
  reference: string
  category: SupportCategory
  status: SupportStatus
  contact_email: string
  user_id: string | null
  booking_id: string | null
  booking: Booking | null
  message: string
  // A visit request (U08) adds `kind: 'visit'` and its answers under `visit`.
  context: SupportRequestBody['context'] & { kind?: 'visit'; visit?: VisitAnswers }
  created_at: string
  updated_at: string
}

export type PaginatedSupportRequests = {
  requests: SupportRequestRow[]
  total: number
  page: number
  page_size: number
}

// Money on the billing statement (I02) travels as the API's `Decimal`
// strings ("221.00"); `formatCurrency(Number(x))` renders them.
export type BillingKind = 'pack' | 'hourly' | 'mixed' | 'manual'
export type BillingChannel = 'online' | 'manual'

export type BillingKindTotals = {
  count: number
  amount: string
  hours: string
}

export type BillingPackSales = BillingKindTotals & {
  package_id: string | null
  name: string
}

export type BillingSummary = {
  from: string
  to: string
  received_total: string
  by_channel: { online: string; manual: string }
  pack_sales: BillingPackSales[]
  hourly: BillingKindTotals
  mixed: BillingKindTotals
  manual: BillingKindTotals
  transactions_count: number
  invoiced_amount: string
  pending_amount: string
}

export type InvoicedFilter = 'all' | 'pending' | 'done'
export type BillingPeriod = { from: string; to: string }

export type BillingTransaction = {
  kind: BillingKind
  id: string
  paid_at: string
  label: string
  amount: string
  hours: string
  channel: BillingChannel
  invoice_id: string | null
}

export type BillingUser = {
  id: string
  name: string | null
  email: string
  tax_id: string | null
  billing_name: string | null
  billing_address: string | null
}

export type StatementLine = {
  user: BillingUser
  amount: string
  hours: string
  transactions_count: number
  breakdown: { packs: { name: string; count: number }[]; hourly_hours: string; mixed_hours: string; manual_hours: string }
  invoiced_amount: string
  pending_amount: string
  transactions: BillingTransaction[]
}

export type BillingStatement = BillingPeriod & { invoiced: InvoicedFilter; lines: StatementLine[] }

// An invoice the operator registered (I05): a record of a fatura issued
// elsewhere, never issued here.
export type InvoiceItem = { kind: 'booking' | 'purchase'; id: string }
export type Invoice = {
  id: string
  org_id: string
  user_id: string
  number: string
  issued_at: string
  period_from: string
  period_to: string
  amount: string
  hours: string
  currency: string
  note: string | null
  has_pdf: boolean
  created_by_admin_id: string | null
  created_at: string
  updated_at: string
  user: { id: string; name: string | null; email: string; tax_id: string | null; billing_name: string | null }
  items: InvoiceItem[]
}
export type MyInvoice = Pick<Invoice, 'id' | 'number' | 'issued_at' | 'period_from' | 'period_to' | 'amount' | 'hours' | 'currency' | 'has_pdf'>
export type InvoiceFilters = { user_id?: string; from?: string; to?: string }
export type InvoiceCreateBody = {
  user_id: string
  number: string
  issued_at: string
  period_from: string
  period_to: string
  amount: string
  hours: string
  transaction_ids: string[]
  note?: string
  notify?: boolean
  pdf?: File | null
}
export type InvoiceUpdateBody = { number?: string; issued_at?: string; note?: string; pdf?: File | null; remove_pdf?: boolean }

export type AdminStats = {
  total_bookings: number
  // All-time money received (I03): card bookings, manual amounts and pack
  // sales, counted once at `paid_at`.
  total_revenue: string
  occupancy_rate: number
  active_users: number
  this_month: BillingSummary
}

export type OrgMembership = {
  org_id: string
  role: 'owner' | 'admin' | 'member'
}

export type Membership = {
  org_id: string
  org_name: string
  org_slug: string
  role: 'owner' | 'admin' | 'member'
}

// A02: a stretch of time the operator took a room out of service.
export type RoomBlock = {
  id: string
  org_id: string
  room_id: string
  start_time: string
  end_time: string
  reason: string
  created_by: string | null
  created_at: string
}

// A01: what PUT /admin/bookings/:id accepts — any subset.
export type AdminBookingPatch = {
  status?: Booking['status']
  start_time?: string
  end_time?: string
  room_id?: string
  admin_note?: string | null
  // G04: the customer-visible note, and the price override (needs a reason).
  notes?: string | null
  total_amount?: number
  // K01: cancelling credits the paid hours unless this is false (then a
  // reason is required).
  credit_hours?: boolean
  reason?: string
}

// ── Part A1's admin endpoints (G01–G04) ───────────────────────────────────

// One row of the audit trail (G01).
export type AuditActor = { id: string; name: string | null; email: string }
export type AdminAction = {
  id: string
  org_id: string
  actor: AuditActor | null
  entity_type: AuditEntityType
  entity_id: string
  action: string
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  reason: string | null
  request_id: string | null
  created_at: string
}
export type AuditEntityType =
  | 'space' | 'room' | 'availability_rule' | 'room_block' | 'booking' | 'user'
  | 'package' | 'purchase' | 'support_request' | 'organization'
export type PaginatedActions = { actions: AdminAction[]; total: number; page: number; page_size: number }
export type AuditFilters = {
  entity_type?: AuditEntityType
  entity_id?: string
  actor?: string
  from?: string
  to?: string
  page?: number
  page_size?: number
}

// The admin's space/room/booking/package pages (G04).
export type BookingCounts = { total: number; upcoming: number }
export type AdminSpaceDetail = { space: Space; photo_count: number; bookings: BookingCounts }
export type AdminRoomDetail = {
  room: Room
  space: Space
  rules: AvailabilityRule[]
  blocks: RoomBlock[]
  photo_count: number
  bookings: BookingCounts
}
// K01: the credit a cancelled paid booking left in the customer's bank.
export type CancellationCredit = {
  id: string
  hours_total: number
  hours_remaining: number
  status: UserPackagePurchase['status']
  expires_at: string
}
export type AdminBookingDetail = {
  booking: Booking & { stripe_checkout_session_id: string | null; cancellation_credit?: CancellationCredit | null }
  history: AdminAction[]
}
export type AdminPackageDetail = {
  package: Package
  purchases: { total: number; active: number }
  hours_outstanding: number
}

// The blockers a refused hard delete lists (G02): `detail.blockers` of a 409.
export type DeleteBlockers =
  | Array<{ room_id: string; name: string; bookings: number }>
  | Record<string, number | string>
  | Array<Record<string, unknown>>

// Users (G03/G04).
export type AdminUserCreateBody = { email: string; name?: string; password?: string }
// What an invoice to the customer names (I04); blank clears a field.
export type BillingDetails = { tax_id: string | null; billing_name: string | null; billing_address: string | null }
export type AdminUserPatch = Partial<BillingDetails> & { name?: string | null; email?: string; disabled_at?: string | null }
export type AnonymisedUser = { id: string; email: string; name: string | null; disabled_at: string | null }

// Purchases (G04): the list carries the customer alongside each row.
export type AdminPurchaseRow = AdminPurchase & { user: AuditActor }
export type PaginatedPurchases = { purchases: AdminPurchaseRow[]; total: number; page: number; page_size: number }
export type PurchaseDebit = {
  booking_id: string
  hours: number
  start_time: string
  end_time: string
  status: string
  room_name: string | null
}
export type AdminPurchaseDetail = { purchase: AdminPurchase; user: AuditActor; debits: PurchaseDebit[] }
export type PurchaseFilters = {
  user_id?: string
  package_id?: string
  status?: UserPackagePurchase['status']
  expiring_before?: string
  page?: number
  page_size?: number
}

// Support (G04): the detail carries the note and the person.
export type SupportRequestDetail = SupportRequestRow & { admin_note: string | null; user: AuditActor | null }

// Organisation settings (G04).
export type OrganizationSettings = {
  id: string
  name: string
  slug: string
  plan: string
  contact_email: string | null
  contact_phone: string | null
  timezone: string
  created_at: string
  updated_at: string
}
// The organisation's public contact on the space detail (G04); nulls when unset.
export type PublicContact = { email: string | null; phone: string | null }

export type OrganizationSettingsPatch = {
  name?: string
  contact_email?: string | null
  contact_phone?: string | null
  timezone?: string
}

// B61: the email gateway as the operator sees it — never the provider key.
export type EmailFailure = { at: string; to: string; subject: string; error: string }
export type EmailStatus = {
  mode: 'stub' | 'ses' | 'live'
  from_address: string
  support_inbox: string
  test_hooks_enabled: boolean
  recent_failures: EmailFailure[]
}
export type EmailTestResult = { delivered: boolean; to: string }

// Smart-lock access (L01). The customer sees their own PIN; the operator sees
// status and per-lock sync, never the clear PIN.
export interface AccessDevice {
  device_id: string
  sync_status: 'pending' | 'synced' | 'failed' | 'revoke_pending'
  synced_at: string | null
}
export interface CustomerPin {
  status: 'active' | 'dormant' | 'revoked' | 'none'
  pin: string | null
  rotated_at: string | null
  devices: AccessDevice[]
}
export interface AdminAccessDevice extends AccessDevice {
  last_error: string | null
}
export interface AdminAccess {
  status: 'active' | 'dormant' | 'revoked' | null
  created_at: string | null
  rotated_at: string | null
  last_used_at: string | null
  devices: AdminAccessDevice[]
}

// L02: the lock trail.
export interface AccessEvent {
  occurred_at: string
  kind: string
  verdict: string | null
}
export interface VerdictRow {
  verdict: string
  delta_minutes: number | null
  entered_at: string
  departure_estimate_at: string | null
  departure_confidence: string
  device_id: string
  booking_id: string | null
  customer_name: string | null
  customer_email: string | null
}
export interface AccessReport {
  week_start: string
  week_end: string
  counts: Record<string, number>
  verdicts: VerdictRow[]
}
export interface BookingAccess {
  verdict: string | null
  entered_at: string | null
  departure_estimate_at: string | null
  departure_confidence: string | null
}
