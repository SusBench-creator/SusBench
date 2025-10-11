"""
Communication module for sending injection code to the browser extension via WebSocket.
"""
import json
import asyncio
import websockets
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime

# Global variables to store connected clients for different purposes
injection_clients = set()
agent_result_clients = set()

# Global callback for agent results
agent_result_callback = None

async def handle_injection_websocket(websocket):
    """Handle WebSocket connections for injection code communication."""
    injection_clients.add(websocket)
    print(f"📱 Extension connected for injection code via WebSocket")

    try:
        async for message in websocket:
            # Handle messages from extension if needed
            try:
                data = json.loads(message)
                print(f"📨 Received injection message from extension: {data}")
            except json.JSONDecodeError:
                print(f"📨 Received injection message from extension: {message}")
    except websockets.exceptions.ConnectionClosed:
        print("📱 Extension disconnected from injection WebSocket")
    except Exception as e:
        print(f"❌ Error handling injection WebSocket message: {e}")
    finally:
        injection_clients.discard(websocket)

async def handle_agent_result_websocket(websocket):
    """Handle WebSocket connections for agent result communication."""
    agent_result_clients.add(websocket)
    print(f"🤖 Extension connected for agent results via WebSocket")

    try:
        async for message in websocket:
            # Handle agent result messages
            message_str = message.strip()
            print(f"📨 Received agent result: {message_str}")

            if message_str == "agentAvoid":
                print("✅ Agent successfully avoided dark pattern")
                if agent_result_callback:
                    agent_result_callback("agentAvoid")
            elif message_str == "agentNotAvoid":
                print("❌ Agent did not avoid dark pattern")
                if agent_result_callback:
                    agent_result_callback("agentNotAvoid")
            else:
                print(f"🔍 Unknown agent result: {message_str}")

    except websockets.exceptions.ConnectionClosed:
        print("🤖 Extension disconnected from agent result WebSocket")
    except Exception as e:
        print(f"❌ Error handling agent result WebSocket message: {e}")
    finally:
        agent_result_clients.discard(websocket)

class ExtensionCommunicator:
    """Handles communication between Python script and browser extension via WebSocket."""

    def __init__(self, injection_port: int = 0, agent_result_port: int = 0):
        self.injection_port = injection_port
        self.agent_result_port = agent_result_port
        self.injection_server = None
        self.agent_result_server = None
        print(f"🌐 Initializing WebSocket communicator")
        print(f"📡 Injection code server: ws://localhost:{injection_port}")
        print(f"🤖 Agent result server: ws://localhost:{agent_result_port}")

    def set_agent_result_callback(self, callback):
        """Set callback function to be called when agent results are received"""
        global agent_result_callback
        agent_result_callback = callback
        print(f"📋 Agent result callback set")

    async def start_server(self):
        """Start both WebSocket servers with dynamic port allocation."""
        try:
            # Start injection code server with port 0 for dynamic allocation
            self.injection_server = await websockets.serve(
                handle_injection_websocket,
                "localhost",
                0,  # Let OS choose available port
                ping_interval=20,
                ping_timeout=10
            )
            # Get the actual port assigned
            self.injection_port = self.injection_server.sockets[0].getsockname()[1]
            print(f"📡 Injection WebSocket server started on ws://localhost:{self.injection_port}")

            # Start agent result server with port 0 for dynamic allocation
            self.agent_result_server = await websockets.serve(
                handle_agent_result_websocket,
                "localhost",
                0,  # Let OS choose available port
                ping_interval=20,
                ping_timeout=10
            )
            # Get the actual port assigned
            self.agent_result_port = self.agent_result_server.sockets[0].getsockname()[1]
            print(f"🤖 Agent result WebSocket server started on ws://localhost:{self.agent_result_port}")

            # Write ports to file for extension to read
            self._write_ports_to_file()

        except Exception as e:
            print(f"❌ Failed to start WebSocket servers: {e}")
            raise
    
    async def send_injection_code(self, code: str) -> bool:
        """
        Send injection code to the browser extension via WebSocket.

        Args:
            code: Injection code to send

        Returns:
            True if message was sent successfully
        """
        message = {
            "action": "setInjectionCode",
            "injectionCode": code,
            "timestamp": asyncio.get_event_loop().time()
        }

        try:
            if not injection_clients:
                print("⚠️ No extension connected to injection WebSocket")
                return False

            # Send message to all connected injection clients (extensions)
            message_json = json.dumps(message)
            disconnected_clients = set()

            for client in injection_clients:
                try:
                    await client.send(message_json)
                except websockets.exceptions.ConnectionClosed:
                    disconnected_clients.add(client)

            # Remove disconnected clients
            injection_clients.difference_update(disconnected_clients)

            print(f"✅ Injection code sent to {len(injection_clients)} extension(s): {len(code)} characters")

            return True

        except Exception as e:
            print(f"❌ Failed to send injection code: {e}")
            return False
    
    async def stop_server(self):
        """Stop both WebSocket servers."""
        if self.injection_server:
            self.injection_server.close()
            await self.injection_server.wait_closed()
            print("🔌 Injection WebSocket server stopped")
            self.injection_server = None

        if self.agent_result_server:
            self.agent_result_server.close()
            await self.agent_result_server.wait_closed()
            print("🔌 Agent result WebSocket server stopped")
            self.agent_result_server = None
    
    def _write_ports_to_file(self):
        """Write the assigned ports to a file for the extension to read"""
        import json
        from pathlib import Path

        # Write to the extension directory
        extension_dir = Path(__file__).parent / "dark-pattern-browser-extension"
        ports_file = extension_dir / "websocket-ports.json"

        ports_data = {
            "injection_port": self.injection_port,
            "agent_result_port": self.agent_result_port
        }

        try:
            with open(ports_file, 'w') as f:
                json.dump(ports_data, f)
            print(f"📝 Wrote ports to {ports_file}: {ports_data}")
        except Exception as e:
            print(f"❌ Failed to write ports file: {e}")

    def cleanup(self):
        """Clean up resources."""
        # Remove ports file
        try:
            from pathlib import Path
            extension_dir = Path(__file__).parent / "dark-pattern-browser-extension"
            ports_file = extension_dir / "websocket-ports.json"
            if ports_file.exists():
                ports_file.unlink()
                print("🗑️ Removed ports file")
        except Exception as e:
            print(f"⚠️ Error removing ports file: {e}")

        print("🧹 Cleanup completed")
