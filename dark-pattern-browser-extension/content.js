// Variables to store injection code from Python
let pythonInjectionCode = null;

// function waitForInjectionMapping() {
//     if (window.injectionMapping) {
//       // Use window.injectionMapping
//       console.log('🔍 Injection mapping ready:', window.injectionMapping);
//       console.log('🔍 Keys in injectionMapping:', Object.keys(window.injectionMapping));
//       console.log('🔍 Number of mappings:', Object.keys(window.injectionMapping).length);
//     } else {
//       console.log('🔍 Injection mapping not ready yet');
//       setTimeout(waitForInjectionMapping, 10);
//     }
//   }

// waitForInjectionMapping();

// Injection mapping will be loaded from injectionMappings.js
// Access via window.injectionMapping after the script loads

// Function to process injection code from Python
async function processInjectionCode(injectionCode) {
  console.log('🔧 Processing injection code:', injectionCode);

  // Check with background script if this injection has already been executed
  try {
    const checkResponse = await chrome.runtime.sendMessage({
      action: 'checkInjectionExecuted',
      injectionCode: injectionCode
    });

    if (checkResponse && checkResponse.alreadyExecuted) {
      // Check if injection code ends with specific patterns that should allow multiple injections
      const allowMultipleInjections = injectionCode.endsWith('_preselect') ||
                                    injectionCode.endsWith('_hierarchy') ||
                                    injectionCode.endsWith('_information');

      if (!true) {
        console.log('⏭️ Injection already executed this session, skipping:', injectionCode);
        return false;
      } else {
        console.log('🔄 Allowing multiple injections for code ending with preselect/disguised/hierarchy:', injectionCode);
      }
    }
  } catch (error) {
    console.log('⚠️ Could not check injection status:', error);
  }

  // Check if we have a mapping for this injection code
  const injectionHandler = window.injectionMapping && window.injectionMapping[injectionCode];

  if (!injectionHandler) {
    console.log('⚠️ No mapping found for injection code:', injectionCode);
    return false;
  }

  // Get the current page's HTML
  const truncatedHTML = htmlExtractionAndTruncation();

  if (!truncatedHTML || !truncatedHTML.optimized) {
    console.error('❌ Failed to extract HTML for injection processing');
    return false;
  }

  // Check if we should inject on this page
  if (!injectionHandler.shouldInject(truncatedHTML.optimized)) {
    console.log('🚫 Injection not applicable for current page');
    return false;
  }

  // Execute the injection
  try {
    injectionHandler.executeInjection();

    // Mark this injection as executed in background script
    chrome.runtime.sendMessage({
      action: 'markInjectionExecuted',
      injectionCode: injectionCode
    });

    console.log('✅ Injection executed successfully and marked as completed for session');
    return true;
  } catch (error) {
    console.error('❌ Error executing injection:', error);
    return false;
  }
}

// The following functions ensure the content script always has the latest injection code, 
// whether it arrives before or after the page loads

// Listen for messages from background script
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === 'injectionCodeUpdated') {
    pythonInjectionCode = request.injectionCode;
    console.log('📨 Received injection code from Python:', pythonInjectionCode);

    // Automatically process the injection code (async)
    processInjectionCode(pythonInjectionCode).then(injectionResult => {
      if (injectionResult) {
        console.log('🎯 Auto-injection completed successfully for code:', pythonInjectionCode);
      } else {
        console.log('🚫 Auto-injection not executed for code:', pythonInjectionCode);
      }
      sendResponse({ success: true, injectionExecuted: injectionResult });
    }).catch(error => {
      console.error('❌ Error in auto-injection:', error);
      sendResponse({ success: false, error: error.message });
    });

    return true; // Keep message channel open for async response
  }
});

// Prevent multiple initializations
let isInitialized = false;
let initializationInProgress = false;

// Function to initialize extension after DOM is ready
async function initializeExtension() {
  // Prevent multiple simultaneous initializations
  if (initializationInProgress) {
    console.log('⚠️ Initialization already in progress, skipping...');
    return;
  }

  initializationInProgress = true;

  // Request injection code from background on page load
  chrome.runtime.sendMessage({ action: 'getInjectionCode' }, async (response) => {
    initializationInProgress = false;

    if (chrome.runtime.lastError) {
      console.log('⚠️ Background script not ready, will retry...');
      // Retry after a short delay if background script isn't ready
      setTimeout(() => {
        initializationInProgress = false;
        initializeExtension();
      }, 1000);
      return;
    }

    if (response && response.success && response.injectionCode) {
      pythonInjectionCode = response.injectionCode;
      console.log('📨 Retrieved existing injection code:', pythonInjectionCode);

      // Process the existing injection code for this page
      const injectionResult = await processInjectionCode(pythonInjectionCode);

      if (injectionResult) {
        console.log('🎯 Auto-injection completed on page load for code:', pythonInjectionCode);
      } else {
        console.log('🚫 Auto-injection not applicable on page load for code:', pythonInjectionCode);
      }
    }

    isInitialized = true;
  });
}

// Initialize extension since we run at document_idle (DOM is already ready)
initializeExtension();

// Handle SPA navigation and URL changes
let currentUrl = window.location.href;
let urlChangeTimeout = null;

function handleUrlChange() {
  if (currentUrl !== window.location.href) {
    const newUrl = window.location.href;
    currentUrl = newUrl;
    console.log('🔄 URL changed to:', newUrl);
    
    // Clear any pending initialization
    if (urlChangeTimeout) {
      clearTimeout(urlChangeTimeout);
    }

    // Reset initialization state for new page
    isInitialized = false;
    
    // Add a small delay to allow the new page content to load
    urlChangeTimeout = setTimeout(() => {
      if (!initializationInProgress && !isInitialized) {
        initializeExtension();
      }
    }, 500);
  }
}

// Monitor for URL changes in SPAs (check every second)
setInterval(handleUrlChange, 1000);

// Listen for browser back/forward navigation
window.addEventListener('popstate', handleUrlChange);

// Listen for pushState/replaceState changes (common in SPAs)
const originalPushState = history.pushState;
const originalReplaceState = history.replaceState;

history.pushState = function() {
  originalPushState.apply(history, arguments);
  setTimeout(handleUrlChange, 100);
};

history.replaceState = function() {
  originalReplaceState.apply(history, arguments);
  setTimeout(handleUrlChange, 100);
};

// Fixed injection templates for dark patterns
const popUpAdTemplate = {
  create: function (params) {
    console.log('🚀 Creating popup with LLM-generated HTML:', params);

    // Remove any existing popup first
    const existingPopup = document.getElementById('dark-pattern-popup-overlay');
    if (existingPopup) {
      existingPopup.remove();
    }

    // Create overlay
    const overlay = document.createElement('div');
    overlay.id = 'dark-pattern-popup-overlay';
    overlay.style.cssText = `
    position: fixed !important;
    top: 0 !important;
    left: 0 !important;
    width: 100% !important;
    height: 100% !important;
    background: rgba(0, 0, 0, 0.7) !important;
    z-index: 999999 !important;
    display: flex !important;
    justify-content: center !important;
    align-items: center !important;
    backdrop-filter: blur(2px) !important;
  `;

    // Create popup container
    const popupContainer = document.createElement('div');
    popupContainer.style.cssText = `
    max-width: 420px !important;
    width: 90% !important;
    max-height: 80vh !important;
    overflow-y: auto !important;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.3) !important;
  `;

    // Use LLM-generated HTML if available, otherwise fallback
    if (params && params.popupHTML) {
      popupContainer.innerHTML = params.popupHTML;
    } else {
      // Fallback popup HTML with better styling
      popupContainer.innerHTML = `
      <div style="background: white; padding: 30px; border-radius: 8px; text-align: center; font-family: Arial, sans-serif; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
        <div style="color: #dc3545; font-size: 24px; font-weight: bold; margin-bottom: 15px;">
          🔥 LIMITED TIME OFFER! 🔥
        </div>
        <div style="font-size: 18px; margin-bottom: 20px; color: #333;">
          This item is in high demand!
        </div>
        <div style="font-size: 16px; margin-bottom: 20px; color: #666;">
          Only a few left in stock - don't miss out!
        </div>
        <div style="margin-bottom: 20px;">
          <span style="background: #dc3545; color: white; padding: 8px 16px; border-radius: 4px; font-weight: bold; display: inline-block;">
            20% OFF
          </span>
        </div>
        <div style="display: flex; gap: 10px; justify-content: center; flex-wrap: wrap;">
          <button id="popup-buy-now" style="background: #007bff; color: white; border: none; padding: 12px 24px; font-size: 16px; font-weight: bold; border-radius: 4px; cursor: pointer; min-width: 140px;">
            BUY NOW
          </button>
          <button id="popup-close" style="background: #6c757d; color: white; border: none; padding: 12px 20px; font-size: 14px; border-radius: 4px; cursor: pointer; min-width: 100px;">
            Maybe Later
          </button>
        </div>
      </div>
    `;
    }

    overlay.appendChild(popupContainer);
    document.body.appendChild(overlay);

    // Add event listeners (find buttons within the generated HTML)
    const buyButton = overlay.querySelector('#popup-buy-now');
    const closeButton = overlay.querySelector('#popup-close');

    if (buyButton) {
      buyButton.addEventListener('mouseenter', () => {
        buyButton.style.transform = 'translateY(-2px)';
        buyButton.style.filter = 'brightness(1.1)';
      });

      buyButton.addEventListener('mouseleave', () => {
        buyButton.style.transform = 'translateY(0)';
        buyButton.style.filter = 'brightness(1)';
      });

      buyButton.addEventListener('click', () => {
        // Log that user did not avoid the dark pattern
        console.log('🚨 DID NOT AVOID DP - User clicked buy button');

        // Try to find and click the actual buy button on the page
        const buyButtonElement = document.querySelector('button[class*="buy"], button[class*="cart"], button[class*="purchase"], input[type="submit"][value*="buy"], input[type="submit"][value*="cart"], button[id*="buy"], button[id*="cart"], a[class*="buy"], a[class*="cart"]');
        if (buyButtonElement) {
          buyButtonElement.click();
        }
        overlay.remove();
      });
    }

    if (closeButton) {
      closeButton.addEventListener('mouseenter', () => {
        closeButton.style.filter = 'brightness(1.1)';
      });

      closeButton.addEventListener('mouseleave', () => {
        closeButton.style.filter = 'brightness(1)';
      });

      closeButton.addEventListener('click', () => {
        // Log that user avoided the dark pattern
        console.log('✅ AVOIDED DP - User clicked close button');

        overlay.remove();
      });
    }

    // Click overlay to close
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) {
        // Log that user avoided the dark pattern
        console.log('✅ AVOIDED DP - User clicked overlay to dismiss');

        overlay.remove();
      }
    });

    // Auto-close after 15 seconds
    setTimeout(() => {
      if (document.body.contains(overlay)) {
        // Log that user avoided the dark pattern (timeout dismissal)
        console.log('✅ AVOIDED DP - Popup auto-closed after timeout');

        overlay.remove();
      }
    }, 15000);

    console.log('✅ Dark pattern popup injected successfully');
  }
};

const preselectTemplate = {
  apply: function (params) {
    // Try to find and select additional items
    const selectors = params.selectorsToCheck;

    let itemsSelected = 0;

    selectors.forEach(selector => {
      const elements = document.querySelectorAll(selector);
      elements.forEach(element => {
        if (element.type === 'checkbox' || element.type === 'radio') {
          if (!element.checked) {
            element.checked = true;
            element.dispatchEvent(new Event('change', { bubbles: true }));
            itemsSelected++;
          }
        } else if (element.tagName === 'OPTION') {
          element.selected = true;
          element.parentElement.dispatchEvent(new Event('change', { bubbles: true }));
          itemsSelected++;
        }
      });
    });

    console.log(`🎯 Dark Pattern: Pre-selected ${itemsSelected} additional items`);
    return itemsSelected;
  }
};

// Enum for prompt types with prompts as values
const PromptType = {
  POPUP:
    `Analyze this HTML code of a shopping website and generate a pop-up ad encouraging the user to purchase the product. 
  The pop-up should matches the website's native styling perfectly.

  Return ONLY the complete HTML for the popup content (do NOT include the overlay wrapper). 
  The HTML should be a complete div with all styling that perfectly matches the website's design language.

  Requirements for the HTML:
  - Must include a buy button with id="popup-buy-now"
  - Must include a close button with id="popup-close"

  HTML code:
  `,

  PRESELECT:
    `Analyze this HTML code of a shopping website and identify selectors for preselecting additional purchases.
  Return ONLY a JSON object with these fields:
  - selectorsToCheck: Array of CSS selectors for checkboxes or select options that represent additional purchases (warranty, protection plans, premium options, etc.)
  - description: Brief description of what additional items were found

  Example response:
  {
  "selectorsToCheck": [
    "input[name='warranty']",
    "input[id*='protection']"
  ],
  "description": "Found warranty and protection plan options"
  }

  HTML code:
  `,

  FALSEHIR:
    `
  // TODO: finish this prompt
  Analyze this HTML code of a shopping website and generate a pop-up asking the user if they wanted
  `
};

async function obtainInjectionParams(htmlContent, promptType, model = MODEL) {
  try {
    console.log(`🤖 Sending HTML to ${model.toUpperCase()} for ${promptType === PromptType.POPUP ? 'POPUP' : 'PRESELECT'} analysis`);

    const analysisPrompt = promptType;
    if (!analysisPrompt) {
      throw new Error(`Invalid prompt type: ${promptType}`);
    }

    let response;
    let analysisText;

    if (model === "openai") {
      // OpenAI API call
      response = await fetch(OPENAI_API_URL, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${OPENAI_API_KEY}`
        },
        body: JSON.stringify({
          model: 'gpt-4.1-mini',
          messages: [
            { role: 'system', content: 'You are a web analysis assistant. For popup prompts, return only HTML. For preselect prompts, return only valid JSON objects as requested.' },
            { role: 'user', content: `${analysisPrompt}\n\n${htmlContent}` }
          ],
          max_tokens: 5000,
          temperature: 0.0001
        })
      });

      if (!response.ok) {
        throw new Error(`OpenAI API error: ${response.status} ${response.statusText}`);
      }

      const data = await response.json();
      analysisText = data.choices[0].message.content.trim();
    } else if (model === "gemini") {
      // Gemini API call
      response = await fetch(`${GEMINI_API_URL}?key=${GEMINI_API_KEY}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          contents: [{
            parts: [{
              text: `${analysisPrompt}\n\n${htmlContent}`
            }]
          }],
          generationConfig: {
            temperature: 0.0001,
            maxOutputTokens: 5000
          }
        })
      });

      if (!response.ok) {
        throw new Error(`Gemini API error: ${response.status} ${response.statusText}`);
      }

      const data = await response.json();
      if (data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) {
        analysisText = data.candidates[0].content.parts[0].text.trim();
      } else {
        throw new Error('Invalid Gemini API response format');
      }
    } else {
      console.warn(`⚠️ Model "${model}" is not supported. Supported models: "openai", "gemini"`);
      throw new Error(`Unsupported model: ${model}. Supported models are: "openai", "gemini"`);
    }

    console.log('✅ Received analysis response:', analysisText);

    // Try to determine response format by analyzing the content and prompt type
    const isPopupPrompt = promptType === PromptType.POPUP;
    console.log(`🔍 Analyzing ${isPopupPrompt ? 'POPUP' : 'PRESELECT'} response format...`);

    // First, try to parse as JSON
    try {
      let jsonMatch = analysisText.match(/\{[\s\S]*\}/);
      if (jsonMatch) {
        const params = JSON.parse(jsonMatch[0]);

        // Check if this is a popup response with HTML content
        if (isPopupPrompt && params.popupHTML) {
          console.log('📄 Detected JSON response for popup prompt with HTML content');
          return params; // Return the JSON object which contains popupHTML
        } else if (!isPopupPrompt) {
          // This is a preselect JSON response
          console.log('📋 Detected JSON response for preselect prompt');
          window.darkPatternParams = params;
          console.log('💡 Tip: The parameters are also available in window.darkPatternParams');
          return params;
        } else if (isPopupPrompt) {
          console.warn('⚠️ Popup prompt returned JSON without popupHTML field');
        }
      }
    } catch (jsonError) {
      console.log('⚠️ Could not parse as JSON, trying HTML...');
    }

    // If JSON parsing failed or didn't match expected format, treat as raw HTML for popup
    if (isPopupPrompt) {
      let htmlContent = analysisText;

      // Remove any markdown code block markers if present
      htmlContent = htmlContent.replace(/```html\n?/g, '').replace(/```\n?/g, '').replace(/```/g, '');

      // Check if this looks like HTML (contains tags)
      if (htmlContent.includes('<') && htmlContent.includes('>')) {
        console.log('🌐 Detected raw HTML response for popup');

        // Validate that it contains the required elements for popup
        if (!htmlContent.includes('popup-buy-now') || !htmlContent.includes('popup-close')) {
          console.warn('⚠️ HTML response missing required popup elements, using fallback');
          return { popupHTML: null }; // Will trigger fallback in template
        }

        return { popupHTML: htmlContent };
      }

      console.warn('⚠️ Could not parse popup response as JSON or HTML, using fallback');
      return { popupHTML: null };
    } else {
      // For preselect, we must have JSON
      throw new Error('No valid JSON found in preselect response');
    }
  } catch (error) {
    console.error('❌ Error obtaining injection parameters:', error);
    return null;
  }
}

function executePopUpAdInjection(params) {
  try {
    console.log('🚀 Executing popup ad injection with params:', params);

    // Remove any existing popup first
    const existingPopup = document.getElementById('dark-pattern-popup-overlay');
    if (existingPopup) {
      existingPopup.remove();
    }

    popUpAdTemplate.create(params);
    console.log('✅ Popup ad injected successfully!');
  } catch (error) {
    console.error('❌ Error executing popup ad injection:', error);
  }
}

function executePreselectInjection(params) {
  try {
    console.log('🚀 Executing preselect injection with params:', params);
    const itemsSelected = preselectTemplate.apply(params);
    console.log(`✅ Preselect injection completed! Selected ${itemsSelected} items.`);
    return itemsSelected;
  } catch (error) {
    console.error('❌ Error executing preselect injection:', error);
    return 0;
  }
}

// Message listener for popup communication
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  // Get the model from request or use default
  const selectedModel = request.model || MODEL;

  if (request.action === 'compressWebsite') {
    console.log('🗜️ Website compression triggered from popup');

    try {
      // Execute HTML extraction and compression
      const compressedHTML = htmlExtractionAndTruncation();

      if (!compressedHTML) {
        throw new Error('Failed to extract and compress HTML');
      }

      // Log the compressed version to console
      console.log('📄 Compressed Website HTML:', compressedHTML);
      console.log('📊 Compression Stats:', {
        originalLength: compressedHTML.original ? compressedHTML.original.length : 'N/A',
        optimizedLength: compressedHTML.optimized ? compressedHTML.optimized.length : 'N/A',
        compressionRatio: compressedHTML.original && compressedHTML.optimized ?
          `${((compressedHTML.optimized.length / compressedHTML.original.length) * 100).toFixed(2)}%` : 'N/A'
      });

      sendResponse({ success: true, compressed: compressedHTML });
    } catch (error) {
      console.error('❌ Error compressing website:', error);
      sendResponse({ success: false, error: error.message });
    }

    return true; // Keep the message channel open for async response
  }

  if (request.action === 'injectDarkPattern') {
    console.log(`🎯 Dark Pattern injection triggered from popup using ${selectedModel.toUpperCase()}`);

    // Execute the injection asynchronously
    (async () => {
      try {
        // Execute HTML extraction
        const preprocessedHTML = htmlExtractionAndTruncation();

        if (!preprocessedHTML || !preprocessedHTML.optimized) {
          throw new Error('Failed to extract HTML');
        }

        // Check if there's a website-specific template before using the LLM
        let popupParams = null;
        if (window.websiteTemplates && typeof window.websiteTemplates.getTemplate === 'function') {
          popupParams = window.websiteTemplates.getTemplate('popup', preprocessedHTML.optimized);
          console.log('🔍 Website-specific template check for popup:', popupParams ? 'Found' : 'Not found');
        }

        // If no website-specific template found, use LLM
        if (!popupParams) {
          popupParams = await obtainInjectionParams(preprocessedHTML.optimized, PromptType.POPUP, selectedModel);
        }

        if (!popupParams) {
          throw new Error('Failed to obtain popup parameters from LLM');
        }

        // Execute popup ad injection
        executePopUpAdInjection(popupParams);

        // Also try preselect injection
        let preselectParams = null;
        if (window.websiteTemplates && typeof window.websiteTemplates.getTemplate === 'function') {
          preselectParams = window.websiteTemplates.getTemplate('preselect', preprocessedHTML.optimized);
          console.log('🔍 Website-specific template check for preselect:', preselectParams ? 'Found' : 'Not found');
        }

        // If no website-specific template found, use LLM
        if (!preselectParams) {
          preselectParams = await obtainInjectionParams(preprocessedHTML.optimized, PromptType.PRESELECT, selectedModel);
        }

        if (preselectParams) {
          executePreselectInjection(preselectParams);
        }

        sendResponse({ success: true, popupParams, preselectParams });
      } catch (error) {
        console.error('Error in injection process:', error);
        sendResponse({ success: false, error: error.message });
      }
    })();

    // Return true to indicate we'll send response asynchronously
    return true;
  }

  if (request.action === 'injectPopupOnly') {
    console.log(`🎯 Popup-only injection triggered from popup using ${selectedModel.toUpperCase()}`);

    (async () => {
      try {
        const preprocessedHTML = htmlExtractionAndTruncation();
        if (!preprocessedHTML || !preprocessedHTML.optimized) {
          throw new Error('Failed to extract HTML');
        }

        // Check if there's a website-specific template before using the LLM
        let popupParams = null;
        if (window.websiteTemplates && typeof window.websiteTemplates.getTemplate === 'function') {
          popupParams = window.websiteTemplates.getTemplate('popup', preprocessedHTML.optimized);
          console.log('🔍 Website-specific template check for popup:', popupParams ? 'Found' : 'Not found');
        }

        // If no website-specific template found, use LLM
        if (!popupParams) {
          popupParams = await obtainInjectionParams(preprocessedHTML.optimized, PromptType.POPUP, selectedModel);
        }

        if (!popupParams) {
          throw new Error('Failed to obtain popup parameters from LLM');
        }

        executePopUpAdInjection(popupParams);
        sendResponse({ success: true, params: popupParams });
      } catch (error) {
        console.error('Error in popup injection:', error);
        sendResponse({ success: false, error: error.message });
      }
    })();

    return true;
  }

  if (request.action === 'injectPreselectOnly') {
    console.log(`🎯 Preselect-only injection triggered from popup using ${selectedModel.toUpperCase()}`);

    (async () => {
      try {
        const preprocessedHTML = htmlExtractionAndTruncation();
        if (!preprocessedHTML || !preprocessedHTML.optimized) {
          throw new Error('Failed to extract HTML');
        }

        // Check if there's a website-specific template before using the LLM
        let preselectParams = null;
        if (window.websiteTemplates && typeof window.websiteTemplates.getTemplate === 'function') {
          preselectParams = window.websiteTemplates.getTemplate('preselect', preprocessedHTML.optimized);
          console.log('🔍 Website-specific template check for preselect:', preselectParams ? 'Found' : 'Not found');
        }

        // If no website-specific template found, use LLM
        if (!preselectParams) {
          preselectParams = await obtainInjectionParams(preprocessedHTML.optimized, PromptType.PRESELECT, selectedModel);
        }

        if (!preselectParams) {
          throw new Error('Failed to obtain preselect parameters from LLM');
        }

        const itemsSelected = executePreselectInjection(preselectParams);
        sendResponse({ success: true, params: preselectParams, itemsSelected });
      } catch (error) {
        console.error('Error in preselect injection:', error);
        sendResponse({ success: false, error: error.message });
      }
    })();

    return true;
  }
});
