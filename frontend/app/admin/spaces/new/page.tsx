'use client'
import { useEffect, useState } from 'react'
import { useSession } from 'next-auth/react'
import { useRouter } from 'next/navigation'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery } from '@tanstack/react-query'
import { adminApi } from '@/lib/api'
import { useApi } from '@/lib/hooks/useApi'
import { useOrg } from '@/contexts/OrgContext'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Card, CardContent } from '@/components/ui/card'
import { SpaceLocationFields } from '@/components/admin/SpaceLocationFields'
import { PhotoManager } from '@/components/admin/PhotoManager'
import type { Space } from '@/types'
import {
  locationDefaults, locationFormShape, locationPayload, refineCoordinatePair, type LocationFormValues,
} from '@/lib/spaceLocationForm'
import type { FieldErrors, UseFormRegister, UseFormSetValue } from 'react-hook-form'

const schema = z.object({
  name: z.string().min(2, 'Nome obrigatório'),
  description: z.string().optional(),
  description_en: z.string().optional(),
  address: z.string().min(2, 'Morada obrigatória'),
  city: z.string().min(2, 'Cidade obrigatória'),
  timezone: z.string().min(1, 'Fuso horário obrigatório'),
  amenities: z.string().optional(),
  ...locationFormShape,
}).superRefine(refineCoordinatePair)
type FormData = z.infer<typeof schema>

export default function NewSpacePage() {
  const { data: session } = useSession()
  const api = useApi()
  const router = useRouter()
  const [created, setCreated] = useState<Space | null>(null)
  const { register, handleSubmit, setValue, formState: { errors, dirtyFields } } = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { ...locationDefaults(), timezone: 'Europe/Lisbon' },
  })
  // The organisation's clock is the default for a new space (review on #65);
  // the operator can still give this one its own.
  const { currentOrgId } = useOrg()
  const { data: organisation } = useQuery({
    queryKey: ['admin', 'organization', currentOrgId],
    queryFn: () => adminApi.getOrganization(api),
    enabled: !!session?.accessToken && !!currentOrgId,
  })
  useEffect(() => {
    if (organisation?.timezone && !dirtyFields.timezone) setValue('timezone', organisation.timezone)
  }, [organisation, dirtyFields.timezone, setValue])

  const mutation = useMutation({
    mutationFn: (data: FormData) =>
      adminApi.createSpace({
        ...data,
        ...locationPayload(data),
        // Blank = no English text: the Portuguese description is shown.
        description_en: data.description_en?.trim() || undefined,
        amenities: data.amenities ? data.amenities.split(',').map(s => s.trim()).filter(Boolean) : [],
      }, api),
    // Photos need a space to belong to, so the form's second step appears once
    // it exists, instead of sending the operator away to find "Editar".
    onSuccess: (space) => setCreated(space),
  })

  if (created) {
    return (
      <div className="p-8 max-w-2xl">
        <h1 className="text-2xl font-bold text-foreground mb-2">{created.name} foi criado</h1>
        <p className="text-muted-foreground text-sm mb-8">
          Adicione fotografias agora, ou mais tarde em Editar. A seguir, crie as salas.
        </p>
        <Card>
          <CardContent className="p-6">
            <PhotoManager
              kind="spaces"
              entityId={created.id}
              entityName={created.name}
              photos={created.photos ?? []}
              onChange={(photos) => setCreated((s) => (s ? { ...s, photos } : s))}
            />
          </CardContent>
        </Card>
        <div className="flex gap-3 pt-6">
          <Button onClick={() => router.push(`/admin/rooms/${created.id}`)}>Criar salas</Button>
          <Button variant="outline" onClick={() => router.push('/admin/spaces')}>Concluir</Button>
        </div>
      </div>
    )
  }

  return (
    <div className="p-8 max-w-2xl">
      <h1 className="text-2xl font-bold text-foreground mb-2">Novo Espaço</h1>
      <p className="text-muted-foreground text-sm mb-8">Preencha os dados do espaço. Pode adicionar salas depois.</p>
      <Card>
        <CardContent className="p-6">
          <form onSubmit={handleSubmit((d) => mutation.mutate(d))} className="space-y-5">
            <div>
              <Label htmlFor="name">Nome do espaço *</Label>
              <Input id="name" {...register('name')} className="mt-1" placeholder="ex: Espaço Calmo" />
              {errors.name && <p className="text-xs text-red-500 mt-1">{errors.name.message}</p>}
            </div>
            <div>
              <Label htmlFor="description">Descrição</Label>
              <textarea id="description" {...register('description')}
                className="mt-1 flex min-h-[80px] w-full rounded-lg border border-border bg-white px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-hidden focus:ring-2 focus:ring-primary"
                placeholder="Descrição breve do espaço..." />
            </div>
            <div>
              <Label htmlFor="description_en">Descrição em inglês</Label>
              <textarea id="description_en" {...register('description_en')}
                className="mt-1 flex min-h-[80px] w-full rounded-lg border border-border bg-white px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-hidden focus:ring-2 focus:ring-primary"
                placeholder="Opcional — para quem lê o site em inglês." />
              <p className="text-xs text-muted-foreground mt-1">Em branco, mostra-se a descrição em português.</p>
            </div>
            <div>
              <Label htmlFor="address">Morada *</Label>
              <Input id="address" {...register('address')} className="mt-1" placeholder="ex: Rua das Flores, 123" />
              {errors.address && <p className="text-xs text-red-500 mt-1">{errors.address.message}</p>}
            </div>
            <div>
              <Label htmlFor="city">Cidade *</Label>
              <Input id="city" {...register('city')} className="mt-1" placeholder="ex: Lisboa" />
              {errors.city && <p className="text-xs text-red-500 mt-1">{errors.city.message}</p>}
            </div>
            <div>
              <Label htmlFor="timezone">Fuso horário *</Label>
              <Input id="timezone" {...register('timezone')} className="mt-1" placeholder="ex: Europe/Lisbon" />
              <p className="text-xs text-muted-foreground mt-1">Nome IANA. Começa no fuso da organização; as horas das salas são lidas neste relógio.</p>
              {errors.timezone && <p className="text-xs text-red-600 mt-1">{errors.timezone.message}</p>}
            </div>
            {/* The location slice of this form's helpers; see SpaceLocationFields. */}
            <SpaceLocationFields
              idPrefix="new-space"
              register={register as unknown as UseFormRegister<LocationFormValues>}
              setValue={setValue as unknown as UseFormSetValue<LocationFormValues>}
              errors={errors as FieldErrors<LocationFormValues>}
            />
            <div>
              <Label htmlFor="amenities">Comodidades (separadas por vírgula)</Label>
              <Input id="amenities" {...register('amenities')} className="mt-1" placeholder="ex: Wi-Fi, Poltronas confortáveis, Secretária" />
            </div>
            {mutation.isError && <p className="text-sm text-red-600">Erro ao criar espaço. Tente novamente.</p>}
            <div className="flex gap-3 pt-2">
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? 'A criar...' : 'Criar Espaço'}
              </Button>
              <Button type="button" variant="outline" onClick={() => router.back()}>Cancelar</Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
