import OpenAI from 'openai';

function fallbackAnalysis() {
  return {
    screenshotProvided: true,
    chartReadable: false,
    candlesClean: false,
    zoneRespected: false,
    invalidationClear: false,
    summary: 'Automatic image analysis is unavailable because OPENAI_API_KEY is missing or the request failed.',
  };
}

export async function analyzeScreenshot(imageUrl, symbol, timeframe) {
  const apiKey = process.env.OPENAI_API_KEY;
  if (!apiKey) return fallbackAnalysis();

  try {
    const client = new OpenAI({ apiKey });
    const prompt = `You are checking a trading chart screenshot for ${symbol} on ${timeframe}. Return strict JSON only with keys: chartReadable, candlesClean, zoneRespected, invalidationClear, summary. Use booleans for the first 4 keys. summary should be 1 short sentence.`;

    const response = await client.responses.create({
      model: 'gpt-4.1-mini',
      input: [
        {
          role: 'user',
          content: [
            { type: 'input_text', text: prompt },
            { type: 'input_image', image_url: imageUrl }
          ]
        }
      ],
      text: {
        format: {
          type: 'json_schema',
          name: 'chart_review',
          schema: {
            type: 'object',
            additionalProperties: false,
            properties: {
              chartReadable: { type: 'boolean' },
              candlesClean: { type: 'boolean' },
              zoneRespected: { type: 'boolean' },
              invalidationClear: { type: 'boolean' },
              summary: { type: 'string' }
            },
            required: ['chartReadable', 'candlesClean', 'zoneRespected', 'invalidationClear', 'summary']
          }
        }
      }
    });

    const out = JSON.parse(response.output_text);
    return {
      screenshotProvided: true,
      chartReadable: !!out.chartReadable,
      candlesClean: !!out.candlesClean,
      zoneRespected: !!out.zoneRespected,
      invalidationClear: !!out.invalidationClear,
      summary: out.summary || 'Chart analyzed.'
    };
  } catch {
    return fallbackAnalysis();
  }
}
