#!/usr/bin/env node

// Set default PORT if not already set.
// 5056 is Word's web head per WORKORDER_word-rehead (the API is 5055).
if (!process.env.PORT) {
  process.env.PORT = '5056';
}

// Start the Next.js standalone server
require('./.next/standalone/server.js');
