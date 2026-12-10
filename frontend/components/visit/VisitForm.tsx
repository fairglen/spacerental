'use client'
import { useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { useSession } from 'next-auth/react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { CheckCircle2 } from 'lucide-react'
import { createAuthenticatedApi, supportApi } from '@/lib/api'
import { statusOf } from '@/lib/httpError'
import { useT, type Locale } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { PRIVACY_URL, VISIT_COPY, VISIT_DAYS, VISIT_LIMITS, VISIT_TIMES, type VisitCopy } from '@/components/visit/copy'

// What the API accepts too (schemas/support.py): digits with the usual
// separators, an optional leading +, six to fifteen digits.
const PHONE_PATTERN = /^\+?[0-9][0-9 ()./-]*$/
const digitsOf = (value: string) => value.replace(/\D/g, '').length

// Baked in at build time by next.config.js; "dev" when nothing is set.
const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || 'dev'

// Built per language so a field's error follows the language switcher.
function schemaFor(copy: VisitCopy) {
  return z.object({
    name: z.string().trim().min(2, copy.errors.name).max(VISIT_LIMITS.name, copy.errors.name),
    email: z.string().trim().email(copy.errors.email),
    phone: z
      .string()
      .trim()
      .max(VISIT_LIMITS.phone, copy.errors.phone)
      .regex(PHONE_PATTERN, copy.errors.phone)
      .refine((value) => digitsOf(value) >= 6 && digitsOf(value) <= 15, copy.errors.phone),
    profession: z.string().trim().min(2, copy.errors.profession).max(VISIT_LIMITS.profession, copy.errors.profession),
    preferred_days: z.array(z.enum(VISIT_DAYS)),
    preferred_times: z.array(z.enum(VISIT_TIMES)),
    message: z.string().max(VISIT_LIMITS.message, copy.errors.message.replace('{max}', String(VISIT_LIMITS.message))),
    consent: z.boolean().refine((value) => value, copy.errors.consent),
    // Honeypot: invisible to people, filled by bots; the API drops the request.
    website: z.string(),
  })
}
type FormValues = z.infer<ReturnType<typeof schemaFor>>

const CHIP =
  'inline-flex cursor-pointer select-none items-center rounded-full border border-border bg-white px-3 py-1.5 text-sm text-foreground transition-colors peer-checked:border-primary peer-checked:bg-primary peer-checked:text-primary-foreground peer-focus-visible:ring-2 peer-focus-visible:ring-primary peer-focus-visible:ring-offset-2'

function FieldError({ id, message }: { id: string; message?: string }) {
  if (!message) return null
  return <p id={id} role="alert" className="mt-1 text-xs text-red-600">{message}</p>
}

/**
 * The "Agendar visita" form (U08). It reuses the help form's plumbing — the
 * same endpoint family, receipt, honeypot and throttle (routers/support.py)
 * — and its primitives; the request lands in the operator's inbox and the
 * visitor gets a reference and a confirmation by email.
 */
export function VisitForm({ locale }: { locale: Locale }) {
  const copy = VISIT_COPY[locale]
  const t = useT()
  const { data: session, status } = useSession()
  const signedIn = status === 'authenticated'
  const accountEmail = session?.user?.email ?? ''
  const api = useMemo(() => createAuthenticatedApi(session?.accessToken), [session?.accessToken])
  const schema = useMemo(() => schemaFor(copy), [copy])
  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { name: '', email: '', phone: '', profession: '', preferred_days: [], preferred_times: [], message: '', consent: false, website: '' },
  })
  const [submitError, setSubmitError] = useState('')
  const [sent, setSent] = useState<{ reference: string; email: string } | null>(null)

  // A signed-in customer is answered at their account's address, as on the
  // help form: the API ignores any other, so the field shows that one.
  useEffect(() => {
    if (signedIn && accountEmail) setValue('email', accountEmail)
  }, [signedIn, accountEmail, setValue])

  // The confirmation replaces a form the visitor had scrolled to the end of:
  // bring it on screen, below the sticky bar, and move focus to its heading.
  const successRef = useRef<HTMLDivElement>(null)
  const successHeadingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (!sent) return
    successRef.current?.scrollIntoView?.({ block: 'start' })
    successHeadingRef.current?.focus({ preventScroll: true })
  }, [sent])

  const onSubmit = async (values: FormValues) => {
    setSubmitError('')
    try {
      const receipt = await supportApi.createVisit(
        {
          name: values.name,
          email: values.email,
          phone: values.phone,
          profession: values.profession,
          preferred_days: values.preferred_days,
          preferred_times: values.preferred_times,
          message: values.message.trim(),
          consent: true,
          locale,
          context: {
            page_url: window.location.href,
            viewport: `${window.innerWidth}x${window.innerHeight}`,
            user_agent: navigator.userAgent,
            app_version: APP_VERSION,
            timestamp: new Date().toISOString(),
          },
          website: values.website,
        },
        signedIn ? api : undefined,
      )
      setSent({ reference: receipt.reference, email: signedIn && accountEmail ? accountEmail : values.email })
    } catch (error) {
      const code = statusOf(error)
      setSubmitError(
        code === 401 ? copy.errors.session
          : code === 422 ? copy.errors.invalid
            : code === 429 ? t('errors.too_many_requests')
              : code === undefined ? t('errors.offline')
                : copy.errors.generic,
      )
    }
  }

  if (sent) {
    return (
      <div ref={successRef} role="status" data-testid="visit-success" className="scroll-mt-24 rounded-xl border border-primary/40 bg-accent p-6 sm:p-8">
        <CheckCircle2 className="h-8 w-8 text-primary" aria-hidden />
        <h2 ref={successHeadingRef} tabIndex={-1} className="mt-3 text-xl font-semibold text-foreground focus:outline-hidden">
          {copy.success.title}
        </h2>
        <p className="mt-2 text-sm text-foreground">
          {copy.success.reference} <strong>#{sent.reference}</strong>. {copy.success.body.replace('{email}', sent.email)}
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Button asChild>
            <Link href="/spaces">{copy.success.rooms}</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href="/">{copy.success.home}</Link>
          </Button>
        </div>
      </div>
    )
  }

  const optional = <span className="font-normal text-muted-foreground">({copy.fields.optional})</span>

  return (
    <form onSubmit={handleSubmit(onSubmit)} noValidate className="space-y-5 rounded-xl border border-border bg-white p-6 sm:p-8">
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Label htmlFor="visit-name">{copy.fields.name}</Label>
          <Input id="visit-name" {...register('name')} required maxLength={VISIT_LIMITS.name} autoComplete="name" className="mt-1"
            aria-invalid={!!errors.name} aria-describedby={errors.name ? 'visit-name-error' : undefined} />
          <FieldError id="visit-name-error" message={errors.name?.message} />
        </div>
        <div>
          <Label htmlFor="visit-email">{copy.fields.email}</Label>
          <Input id="visit-email" type="email" {...register('email')} required readOnly={signedIn} autoComplete="email"
            placeholder={copy.fields.emailPlaceholder} className={signedIn ? 'mt-1 bg-accent/50' : 'mt-1'}
            aria-invalid={!!errors.email} aria-describedby={errors.email ? 'visit-email-error' : undefined} />
          <FieldError id="visit-email-error" message={errors.email?.message} />
        </div>
        <div>
          <Label htmlFor="visit-phone">{copy.fields.phone}</Label>
          <Input id="visit-phone" type="tel" {...register('phone')} required maxLength={VISIT_LIMITS.phone} autoComplete="tel"
            placeholder={copy.fields.phonePlaceholder} className="mt-1"
            aria-invalid={!!errors.phone} aria-describedby={errors.phone ? 'visit-phone-error' : undefined} />
          <FieldError id="visit-phone-error" message={errors.phone?.message} />
        </div>
        <div className="sm:col-span-2">
          <Label htmlFor="visit-profession">{copy.fields.profession}</Label>
          <Input id="visit-profession" {...register('profession')} required maxLength={VISIT_LIMITS.profession} autoComplete="organization-title"
            placeholder={copy.fields.professionPlaceholder} className="mt-1"
            aria-invalid={!!errors.profession} aria-describedby={errors.profession ? 'visit-profession-error' : undefined} />
          <FieldError id="visit-profession-error" message={errors.profession?.message} />
        </div>
      </div>

      <fieldset>
        <legend className="text-sm font-medium text-foreground">{copy.fields.days} {optional}</legend>
        <p className="mt-0.5 text-xs text-muted-foreground">{copy.fields.daysHint}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {VISIT_DAYS.map((day) => (
            <label key={day}>
              <input type="checkbox" value={day} {...register('preferred_days')} className="peer sr-only" />
              <span className={CHIP}>{copy.days[day]}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend className="text-sm font-medium text-foreground">{copy.fields.times} {optional}</legend>
        <p className="mt-0.5 text-xs text-muted-foreground">{copy.fields.timesHint}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {VISIT_TIMES.map((time) => (
            <label key={time}>
              <input type="checkbox" value={time} {...register('preferred_times')} className="peer sr-only" />
              <span className={CHIP}>{copy.times[time]}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <Label htmlFor="visit-message">{copy.fields.message} {optional}</Label>
        <Textarea id="visit-message" {...register('message')} rows={4} maxLength={VISIT_LIMITS.message}
          placeholder={copy.fields.messagePlaceholder} className="mt-1"
          aria-invalid={!!errors.message} aria-describedby={errors.message ? 'visit-message-error' : undefined} />
        <FieldError id="visit-message-error" message={errors.message?.message} />
      </div>

      <div>
        <div className="flex items-start gap-2">
          <input id="visit-consent" type="checkbox" {...register('consent')} required
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-border accent-primary"
            aria-invalid={!!errors.consent} aria-describedby={errors.consent ? 'visit-consent-error' : undefined} />
          <p className="text-sm text-foreground">
            <label htmlFor="visit-consent">{copy.fields.consent}</label>{' '}
            <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer" className="font-medium text-primary underline underline-offset-4">
              {copy.fields.privacyLink}
            </a>
          </p>
        </div>
        <FieldError id="visit-consent-error" message={errors.consent?.message} />
      </div>

      {/* Honeypot, as on the help form: off screen and out of the tab order. */}
      <div aria-hidden="true" className="absolute left-[-9999px] h-px w-px overflow-hidden">
        <label htmlFor="visit-website">Website</label>
        <input id="visit-website" type="text" tabIndex={-1} autoComplete="off" {...register('website')} />
      </div>

      {submitError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{submitError}</p>}

      <Button type="submit" size="lg" className="w-full sm:w-auto" disabled={isSubmitting}>
        {isSubmitting ? copy.submitting : copy.submit}
      </Button>
    </form>
  )
}
