// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { SESSION_TTL_SECONDS, readCookie, safeEqual, safeNext, signSession, verifySession } from './gate'

const SECRET = 'test-secret-not-real'
const NOW = 1_800_000_000

describe('session cookie', () => {
  it('signs `<expiry>.<mac>` twelve hours ahead and verifies it until then', async () => {
    const value = await signSession(SECRET, NOW)
    expect(value).toMatch(/^\d+\.[A-Za-z0-9_-]{43}$/)
    expect(value.split('.')[0]).toBe(String(NOW + 12 * 60 * 60))
    expect(SESSION_TTL_SECONDS).toBe(43_200)
    expect(await verifySession(SECRET, value, NOW)).toBe(true)
    expect(await verifySession(SECRET, value, NOW + SESSION_TTL_SECONDS - 1)).toBe(true)
  })

  it('rejects an expired value', async () => {
    const value = await signSession(SECRET, NOW)
    expect(await verifySession(SECRET, value, NOW + SESSION_TTL_SECONDS)).toBe(false)
    expect(await verifySession(SECRET, value, NOW + SESSION_TTL_SECONDS + 1)).toBe(false)
  })

  it('rejects a pushed-out expiry and a changed mac', async () => {
    const value = await signSession(SECRET, NOW)
    const [expiry = '', mac = ''] = value.split('.')
    expect(await verifySession(SECRET, `${Number(expiry) + 3600}.${mac}`, NOW)).toBe(false)
    const flipped = (mac[0] === 'A' ? 'B' : 'A') + mac.slice(1)
    expect(await verifySession(SECRET, `${expiry}.${flipped}`, NOW)).toBe(false)
  })

  it('rejects a value signed with another secret', async () => {
    const value = await signSession('another-secret', NOW)
    expect(await verifySession(SECRET, value, NOW)).toBe(false)
  })

  it.each([
    ['empty', ''],
    ['null', null],
    ['no dot', 'abc'],
    ['non-numeric expiry', `x${NOW}.${'A'.repeat(43)}`],
    ['short mac', `${NOW + 60}.${'A'.repeat(42)}`],
    ['padded mac', `${NOW + 60}.${'A'.repeat(42)}=`],
    ['extra part', `${NOW + 60}.${'A'.repeat(43)}.x`],
  ])('rejects a malformed value (%s)', async (_, value) => {
    expect(await verifySession(SECRET, value, NOW)).toBe(false)
  })
})

describe('safeEqual', () => {
  it('is true only for the same string', async () => {
    expect(await safeEqual('owner', 'owner')).toBe(true)
    expect(await safeEqual('owner', 'owneR')).toBe(false)
    expect(await safeEqual('own', 'owner')).toBe(false)
    expect(await safeEqual('', 'owner')).toBe(false)
    expect(await safeEqual('pässwörd', 'pässwörd')).toBe(true)
  })
})

describe('readCookie', () => {
  it('finds the named cookie among others', () => {
    expect(readCookie('a=1; lp_session=v.1; b=2', 'lp_session')).toBe('v.1')
    expect(readCookie('xlp_session=v', 'lp_session')).toBeNull()
    expect(readCookie(null, 'lp_session')).toBeNull()
  })
})

describe('safeNext', () => {
  it.each([
    ['/', '/'],
    ['/repos', '/repos'],
    ['/?q=1', '/?q=1'],
    ['/#/repos/abc?at=f00', '/#/repos/abc?at=f00'],
    ['/a/../b', '/b'],
    // an encoded slash is not a separator: still a path on this site
    ['/%2F/evil.example', '/%2F/evil.example'],
  ])('keeps the same-site path %s', (next, expected) => {
    expect(safeNext(next)).toBe(expected)
  })

  it.each([
    ['missing', null],
    ['empty', ''],
    ['protocol-relative', '//evil.example'],
    ['backslash', '/\\evil.example'],
    ['dot segment to //host', '/.//evil.example'],
    ['tab inside //', '/\t/evil.example'],
    ['newline inside //', '/\n/evil.example'],
    ['absolute https', 'https://evil.example/'],
    ['javascript scheme', 'javascript:alert(1)'],
    ['relative', 'repos'],
  ])('falls back to / for %s', (_, next) => {
    expect(safeNext(next)).toBe('/')
  })
})
