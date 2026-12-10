import { describe, it, expect } from 'vitest'
import { amenityLabel, spaceDescription } from '@/lib/spaceText'

// U04: tags and descriptions are rows an operator types in Portuguese; the
// English page shows what it can translate and never hides the rest.
describe('amenityLabel', () => {
  it('leaves every tag as typed in Portuguese', () => {
    for (const tag of ['Poltronas confortáveis', 'Secretária', 'Wi-Fi', 'Marquesa']) {
      expect(amenityLabel(tag, 'pt')).toBe(tag)
    }
  })

  it('names the tags every room carries in English', () => {
    expect(['Poltronas confortáveis', 'Secretária', 'Wi-Fi'].map((tag) => amenityLabel(tag, 'en'))).toEqual([
      'Comfortable armchairs',
      'Desk',
      'Wi-Fi',
    ])
  })

  it('shows a tag it does not know as the operator typed it', () => {
    expect(amenityLabel('Marquesa', 'en')).toBe('Marquesa')
    // Padding from "a, b" typed into the admin field does not defeat the lookup.
    expect(amenityLabel(' Secretária ', 'en')).toBe('Desk')
  })
})

describe('spaceDescription', () => {
  const both = { description: 'Salas equipadas.', description_en: 'Fully equipped rooms.' }

  it('picks the text in the reader\'s language', () => {
    expect(spaceDescription(both, 'pt')).toBe('Salas equipadas.')
    expect(spaceDescription(both, 'en')).toBe('Fully equipped rooms.')
  })

  it('falls back to Portuguese when there is no English text', () => {
    expect(spaceDescription({ description: 'Salas equipadas.', description_en: null }, 'en')).toBe('Salas equipadas.')
    expect(spaceDescription({ description: 'Salas equipadas.' }, 'en')).toBe('Salas equipadas.')
    expect(spaceDescription({ description: 'Salas equipadas.', description_en: '' }, 'en')).toBe('Salas equipadas.')
  })

  it('is null when the space says nothing about itself', () => {
    expect(spaceDescription({ description: null, description_en: null }, 'en')).toBeNull()
    expect(spaceDescription({ description: '' }, 'pt')).toBeNull()
  })
})
