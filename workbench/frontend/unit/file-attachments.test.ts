import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  composePromptWithAttachment,
  extractChatFile,
  isBlueprintFilename,
  isSupportedChatFile,
  MAX_ATTACHMENT_BYTES,
  MAX_ATTACHMENT_CHARS,
  splitAttachedPrompt,
} from '../src/file-attachments.ts'

describe('file-attachments', () => {
  it('recognizes supported chat file extensions and distinguishes blueprint exports', () => {
    for (const name of [
      'memo.txt',
      'README.md',
      'orders.csv',
      'invoice.json',
      'contract.docx',
      'audit.pdf',
    ]) {
      assert.equal(isSupportedChatFile(name), true)
    }
    assert.equal(isSupportedChatFile('archive.zip'), false)
    assert.equal(isSupportedChatFile('script.exe'), false)
    assert.equal(isBlueprintFilename('my-agent.agent-bundle.zip'), true)
    assert.equal(isBlueprintFilename('my-agent.foundry-agent.json'), true)
    assert.equal(isBlueprintFilename('invoice.json'), false)
  })

  it('extracts plain-text formats locally in browser (including local preview)', async () => {
    const file = new File(
      ['\ufeff# Policy\r\n\r\nNet 30 terms.\r\n'],
      'policy.md',
      {
        type: 'text/markdown',
      },
    )
    const doc = await extractChatFile(file, { localPreview: true })
    assert.equal(doc.filename, 'policy.md')
    assert.equal(doc.mediaType, 'text/markdown')
    assert.equal(doc.truncated, false)
    assert.equal(doc.text, '# Policy\n\nNet 30 terms.')
    assert.equal(doc.chars, doc.text.length)
  })

  it('truncates long plain-text files cleanly and rejects NUL bytes or oversized files', async () => {
    const longFile = new File(['clause detail '.repeat(3000)], 'long.txt', {
      type: 'text/plain',
    })
    const doc = await extractChatFile(longFile)
    assert.equal(doc.truncated, true)
    assert.ok(doc.chars <= MAX_ATTACHMENT_CHARS)

    const binary = new File([new Uint8Array([0x41, 0x00, 0x42])], 'bad.txt')
    await assert.rejects(
      extractChatFile(binary),
      /binary data rather than plain text/i,
    )

    const oversized = new File(
      [new Uint8Array(MAX_ATTACHMENT_BYTES + 1)],
      'big.txt',
    )
    await assert.rejects(extractChatFile(oversized), /2 MB upload limit/i)
  })

  it('calls POST /api/extract-document for .docx and .pdf and surfaces 422 errors cleanly', async () => {
    let seenUrl = ''
    let seenHeader = ''
    const fakeFetch = (async (
      url: string | URL | Request,
      init?: RequestInit,
    ) => {
      seenUrl = String(url)
      const headers = init?.headers as Record<string, string> | undefined
      seenHeader = headers?.['X-Workbench-Request'] ?? ''
      return new Response(
        JSON.stringify({
          filename: 'contract.docx',
          media_type:
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          chars: 21,
          truncated: false,
          text: 'Travel cap is $2,500.',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    }) as typeof fetch

    const docx = new File(
      [new Uint8Array([0x50, 0x4b, 0x03, 0x04])],
      'contract.docx',
    )
    const doc = await extractChatFile(docx, { fetchImpl: fakeFetch })
    assert.equal(seenUrl, '/api/extract-document')
    assert.equal(seenHeader, '1')
    assert.equal(doc.text, 'Travel cap is $2,500.')

    const pdf = new File([new Uint8Array([0x25, 0x50, 0x44, 0x46])], 'scan.pdf')
    await assert.rejects(
      extractChatFile(pdf, { localPreview: true }),
      /requires a connected Lab server/i,
    )

    const failFetch = (async () =>
      new Response(
        JSON.stringify({
          error: 'no_extractable_text',
          message: 'No readable text could be extracted from this PDF.',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      )) as typeof fetch
    await assert.rejects(
      extractChatFile(pdf, { fetchImpl: failFetch }),
      /No readable text could be extracted/i,
    )
  })

  it('composes and parses delimited document prompts cleanly', () => {
    const composed = composePromptWithAttachment('Check travel caps.', {
      filename: 'contract.docx',
      mediaType:
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      chars: 21,
      truncated: false,
      text: 'Travel cap is $2,500.',
    })
    const parsed = splitAttachedPrompt(composed)
    assert.equal(parsed.message, 'Check travel caps.')
    assert.ok(parsed.attachment)
    assert.equal(parsed.attachment.filename, 'contract.docx')
    assert.equal(parsed.attachment.chars, 21)
    assert.equal(parsed.attachment.truncated, false)
    assert.equal(parsed.attachment.text, 'Travel cap is $2,500.')

    // Empty typed prompt still produces a readable default lead line.
    const noMessage = composePromptWithAttachment('   ', {
      filename: 'notes.txt',
      mediaType: 'text/plain',
      chars: 12,
      truncated: true,
      text: 'Sample notes',
    })
    const parsedNoMessage = splitAttachedPrompt(noMessage)
    assert.equal(
      parsedNoMessage.message,
      'Please review the attached document.',
    )
    assert.equal(parsedNoMessage.attachment?.truncated, true)

    // Plain prompts without an attachment remain untouched.
    const plain = splitAttachedPrompt('Just a regular question.')
    assert.equal(plain.message, 'Just a regular question.')
    assert.equal(plain.attachment, null)
  })
})
