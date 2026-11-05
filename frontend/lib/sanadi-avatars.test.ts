import { describe, expect, it } from 'vitest'
import { SANADI_DEFAULT_AVATAR_PATH, avatarVoiceGender } from './sanadi-avatars'

describe('avatarVoiceGender', () => {
  it('follows the file name prefix', () => {
    expect(avatarVoiceGender('/3D%20Avatars/male-omar.glb')).toBe('male')
    expect(avatarVoiceGender('/3D%20Avatars/female-lina.glb')).toBe('female')
  })
  it('defaults to female', () => {
    expect(avatarVoiceGender(SANADI_DEFAULT_AVATAR_PATH)).toBe('female')
    expect(avatarVoiceGender('nonsense')).toBe('female')
  })
})
