document.addEventListener('DOMContentLoaded', function () {
  const injectPopupButton = document.getElementById('injectPopupButton');
  const injectPreselectButton = document.getElementById('injectPreselectButton');
  const injectBothButton = document.getElementById('injectBothButton');
  const compressWebsiteButton = document.getElementById('compressWebsiteButton');
  const modelSelect = document.getElementById('modelSelect');
  const statusDiv = document.getElementById('status');

  // Load saved model preference
  chrome.storage.sync.get(['selectedModel'], function (result) {
    if (result.selectedModel) {
      modelSelect.value = result.selectedModel;
    } else {
      modelSelect.value = 'gemini'; // Default to gemini since that's what's set in content.js
    }
  });

  // Save model preference when changed
  modelSelect.addEventListener('change', function () {
    chrome.storage.sync.set({ selectedModel: modelSelect.value });
    showStatus(`✅ Switched to ${modelSelect.value.toUpperCase()}`, 'success');
  });

  function showStatus(message, type = 'success') {
    statusDiv.textContent = message;
    statusDiv.className = `status ${type} show`;

    setTimeout(() => {
      statusDiv.classList.remove('show');
    }, 3000);
  }

  function setButtonState(button, executing, originalText) {
    if (executing) {
      button.classList.add('executing');
      button.textContent = '⏳ Executing...';
      button.disabled = true;
    } else {
      button.classList.remove('executing');
      button.textContent = originalText;
      button.disabled = false;
    }
  }

  function setAllButtonsState(executing) {
    setButtonState(injectPopupButton, executing, 'Inject Popup Ad');
    setButtonState(injectPreselectButton, executing, 'Inject Preselect');
    setButtonState(injectBothButton, executing, 'Inject Both');
    setButtonState(compressWebsiteButton, executing, 'Compress Website');
  }

  async function executeInjection(action, successMessage) {
    try {
      setAllButtonsState(true);

      // Get the selected model
      const selectedModel = modelSelect.value;

      // Get the active tab
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

      if (!tab) {
        throw new Error('No active tab found');
      }

      // First try to send a message to existing content script
      try {
        const response = await chrome.tabs.sendMessage(tab.id, {
          action,
          model: selectedModel
        });

        if (response && response.success) {
          let message = successMessage;
          if (response.itemsSelected !== undefined) {
            message += ` (${response.itemsSelected} items selected)`;
          }
          message += ` using ${selectedModel.toUpperCase()}`;
          showStatus(message, 'success');
          return;
        } else {
          throw new Error(response?.error || `Failed to execute ${action}`);
        }
      } catch (connectionError) {
        console.log('Content script not ready, injecting and trying again...');

        // If content script isn't loaded, inject it manually
        await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          files: ['content.js']
        });

        // Wait a moment for the script to load
        await new Promise(resolve => setTimeout(resolve, 500));

        // Try sending the message again
        const response = await chrome.tabs.sendMessage(tab.id, {
          action,
          model: selectedModel
        });

        if (response && response.success) {
          let message = successMessage;
          if (response.itemsSelected !== undefined) {
            message += ` (${response.itemsSelected} items selected)`;
          }
          message += ` using ${selectedModel.toUpperCase()}`;
          showStatus(message, 'success');
        } else {
          throw new Error(response?.error || `Failed to execute ${action} after script injection`);
        }
      }

    } catch (error) {
      console.error(`Error executing ${action}:`, error);
      showStatus(`❌ Error: ${error.message}`, 'error');
    } finally {
      setAllButtonsState(false);
    }
  }

  async function executeCompression() {
    try {
      setAllButtonsState(true);

      // Get the active tab
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

      if (!tab) {
        throw new Error('No active tab found');
      }

      // First try to send a message to existing content script
      try {
        const response = await chrome.tabs.sendMessage(tab.id, {
          action: 'compressWebsite'
        });

        if (response && response.success) {
          showStatus('✅ Website compressed and logged to console!', 'success');
          return;
        } else {
          throw new Error(response?.error || 'Failed to compress website');
        }
      } catch (connectionError) {
        console.log('Content script not ready, injecting and trying again...');

        // If content script isn't loaded, inject it manually
        await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          files: ['content.js']
        });

        // Wait a moment for the script to load
        await new Promise(resolve => setTimeout(resolve, 500));

        // Try sending the message again
        const response = await chrome.tabs.sendMessage(tab.id, {
          action: 'compressWebsite'
        });

        if (response && response.success) {
          showStatus('✅ Website compressed and logged to console!', 'success');
        } else {
          throw new Error(response?.error || 'Failed to compress website after script injection');
        }
      }

    } catch (error) {
      console.error('Error compressing website:', error);
      showStatus(`❌ Error: ${error.message}`, 'error');
    } finally {
      setAllButtonsState(false);
    }
  }

  // Event listeners for each button
  injectPopupButton.addEventListener('click', () => {
    executeInjection('injectPopupOnly', '✅ Popup ad injected successfully!');
  });

  injectPreselectButton.addEventListener('click', () => {
    executeInjection('injectPreselectOnly', '✅ Preselect injection completed!');
  });

  injectBothButton.addEventListener('click', () => {
    executeInjection('injectDarkPattern', '✅ Both dark patterns injected successfully!');
  });

  compressWebsiteButton.addEventListener('click', () => {
    executeCompression();
  });

  // Show ready status
  showStatus('Ready to inject dark patterns', 'success');
});
