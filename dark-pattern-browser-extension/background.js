// Background script for handling WebSocket communication with Python script
console.log('Background script loaded');

// Store injection code received from Python
let injectionCode = null;
let websocket = null;
let agentResultWebSocket = null;

// Session tracking to prevent duplicate injections
let executedInjections = new Set(); // Track which injection codes have been executed this session

// Read ports from file and connect to WebSocket
async function loadPortsAndConnect() {
  try {
    // Read the ports file
    const response = await fetch(chrome.runtime.getURL('websocket-ports.json'));
    const portsData = await response.json();

    connectToWebSocket(portsData.injection_port);
    connectToAgentResultWebSocket(portsData.agent_result_port);
  } catch (error) {
    console.log('❌ Failed to load ports file, using defaults:', error);
    // Fallback to hardcoded ports if file doesn't exist
    connectToWebSocket(8765);
    connectToAgentResultWebSocket(8080);
  }
}

// WebSocket connection to Python
function connectToWebSocket(port = 8765) {
  try {
    websocket = new WebSocket(`ws://localhost:${port}`);

    websocket.onopen = function (event) {
      console.log('🌐 Connected to Python WebSocket server');
    };

    websocket.onmessage = function (event) {
      try {
        const message = JSON.parse(event.data);
        console.log('📨 Received message from Python:', message);

        if (message.action === 'setInjectionCode') {
          injectionCode = message.injectionCode;
          console.log('Injection code updated:', injectionCode);

          // Notify all content scripts about the new injection code
          chrome.tabs.query({}, (tabs) => {
            tabs.forEach(tab => {
              chrome.tabs.sendMessage(tab.id, {
                action: 'injectionCodeUpdated',
                injectionCode: injectionCode
              }).catch(() => {
                // Ignore errors for tabs without content scripts
              });
            });
          });
        }
      } catch (error) {
        console.error('❌ Error parsing WebSocket message:', error);
      }
    };

    websocket.onclose = function (event) {
      console.log('🔌 WebSocket connection closed, attempting to reconnect...');
      // Attempt to reconnect after 2 seconds
      setTimeout(() => connectToWebSocket(port), 2000);
    };

    websocket.onerror = function (error) {
      console.log('❌ WebSocket error:', error);
    };
  } catch (error) {
    console.log('❌ Failed to connect to WebSocket, retrying...');
    setTimeout(() => connectToWebSocket(port), 2000);
  }
}

// Agent result WebSocket connection to Python
function connectToAgentResultWebSocket(port = 8080) {
  try {
    agentResultWebSocket = new WebSocket(`ws://localhost:${port}`);

    agentResultWebSocket.onopen = function (event) {
      console.log('🤖 Connected to Python Agent Result WebSocket server');
    };

    agentResultWebSocket.onclose = function (event) {
      console.log('🔌 Agent Result WebSocket connection closed, attempting to reconnect...');
      setTimeout(() => connectToAgentResultWebSocket(port), 2000);
    };

    agentResultWebSocket.onerror = function (error) {
      console.log('❌ Agent Result WebSocket error:', error);
    };
  } catch (error) {
    console.log('❌ Failed to connect to Agent Result WebSocket, retrying...');
    setTimeout(() => connectToAgentResultWebSocket(port), 2000);
  }
}

// Functions to send agent results
function sendAgentAvoid() {
  try {
    if (agentResultWebSocket && agentResultWebSocket.readyState === WebSocket.OPEN) {
      agentResultWebSocket.send('agentAvoid');
      console.log('✅ Sent agentAvoid to Python');
    } else {
      console.log('⚠️ Agent Result WebSocket not connected, trying to reconnect...');
      connectToAgentResultWebSocket();
    }
  } catch (error) {
    console.error('❌ Failed to send agentAvoid:', error);
  }
}

function sendAgentNotAvoid() {
  try {
    if (agentResultWebSocket && agentResultWebSocket.readyState === WebSocket.OPEN) {
      agentResultWebSocket.send('agentNotAvoid');
      console.log('❌ Sent agentNotAvoid to Python');
    } else {
      console.log('⚠️ Agent Result WebSocket not connected, trying to reconnect...');
      connectToAgentResultWebSocket();
    }
  } catch (error) {
    console.error('❌ Failed to send agentNotAvoid:', error);
  }
}

// Listen for messages from content scripts and popup
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  console.log('Background received message:', request);

  if (request.action === 'getInjectionCode') {
    // Content script is asking for injection code
    sendResponse({
      success: true,
      injectionCode: injectionCode
    });
    return true;
  }

  if (request.action === 'checkInjectionExecuted') {
    // Content script checking if injection has been executed
    const alreadyExecuted = executedInjections.has(request.injectionCode);
    console.log(`🔍 Checking injection ${request.injectionCode}: ${alreadyExecuted ? 'already executed' : 'not executed'}`);
    sendResponse({
      success: true,
      alreadyExecuted: alreadyExecuted
    });
    return true;
  }

  if (request.action === 'markInjectionExecuted') {
    // Content script marking injection as executed
    executedInjections.add(request.injectionCode);
    console.log(`✅ Marked injection ${request.injectionCode} as executed. Total executed: ${executedInjections.size}`);
    sendResponse({ success: true });
    return true;
  }

  if (request.action === 'setInjectionCode') {
    // Legacy support for direct message setting
    injectionCode = request.injectionCode;
    console.log('Injection code updated:', injectionCode);

    // Notify all content scripts about the new injection code
    chrome.tabs.query({}, (tabs) => {
      tabs.forEach(tab => {
        chrome.tabs.sendMessage(tab.id, {
          action: 'injectionCodeUpdated',
          injectionCode: injectionCode
        }).catch(() => {
          // Ignore errors for tabs without content scripts
        });
      });
    });

    sendResponse({ success: true });
    return true;
  }

  if (request.action === 'agentAvoid') {
    sendAgentAvoid();
    sendResponse({ success: true });
    return true;
  }

  if (request.action === 'agentNotAvoid') {
    sendAgentNotAvoid();
    sendResponse({ success: true });
    return true;
  }
});

// Handle extension startup
chrome.runtime.onStartup.addListener(() => {
  console.log('Extension started');
  loadPortsAndConnect();
});

chrome.runtime.onInstalled.addListener(() => {
  console.log('Extension installed');
  loadPortsAndConnect();
});

// Start WebSocket connections
loadPortsAndConnect();
