#!/bin/bash

# SmartSync Startup Script

# Parse command line arguments
USE_NGROK=false
USE_LOCAL=false
MODE=""
for arg in "$@"; do
    if [ "$arg" = "--ngrok" ]; then
        USE_NGROK=true
    elif [ "$arg" = "--local" ]; then
        USE_LOCAL=true
    elif [ -z "$MODE" ]; then
        MODE="$arg"
    fi
done
MODE=${MODE:-both}

# Global variables for process IDs
BACKEND_PID=""
FRONTEND_PID=""
NGROK_PID=""

echo " Starting SmartSync..."
echo ""

# Function to start backend
start_backend() {
    # Activate virtual environment
    if [ -d ".venv" ]; then
        echo "✓ Activating virtual environment..."
        source .venv/bin/activate
    else
        echo "✗ Error: Virtual environment .venv not found"
        echo "  Run: python -m venv .venv"
        exit 1
    fi

    # Check if Qdrant is running
    echo "✓ Checking Qdrant..."
    if ! docker ps | grep -q qdrant_db; then
        echo "  Starting Qdrant..."
        docker-compose up qdrant -d
        echo "  Waiting for Qdrant to be ready..."
        sleep 5
    else
        echo "  Qdrant already running"
    fi

    # Start FastAPI application
    echo "✓ Starting FastAPI application..."
    echo ""
    if [ "$USE_LOCAL" = true ]; then
        BACKEND_HOST="127.0.0.1"
        BACKEND_URL="http://localhost:8010"
    else
        BACKEND_HOST="0.0.0.0"
        BACKEND_URL="http://$(hostname -I 2>/dev/null | awk '{print $1}' || echo localhost):8010"
    fi

    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  API Docs:     http://localhost:8010/docs"
    echo "  Health Check: http://localhost:8010/health"
    echo "  MCP Info:     http://localhost:8010/mcp/info"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""
    
    # Use --reload only for local development, not when running as a service/remote
    if [ "$USE_LOCAL" = true ]; then
        RELOAD_FLAG="--reload --reload-dir src"
    else
        RELOAD_FLAG=""
    fi

    if [ "$MODE" = "backend" ] && [ "$USE_NGROK" = false ]; then
        uvicorn src.main:app $RELOAD_FLAG --host "$BACKEND_HOST" --port 8010
    else
        uvicorn src.main:app $RELOAD_FLAG --host "$BACKEND_HOST" --port 8010 &
        BACKEND_PID=$!
    fi
}

# Function to start ngrok tunnel
start_ngrok() {
    local port=${1:-8010}

    if ! command -v ngrok &>/dev/null; then
        echo "⚠️  ngrok not found. Install with: brew install ngrok"
        echo "   Then authenticate: ngrok config add-authtoken YOUR_TOKEN"
        return 1
    fi

    ngrok config add-authtoken 3BLEJNfm0ZECtc7zWlqx1YEAq59_CSWDtBuZcm3fZFo4xncN 2>/dev/null

    echo "✓ Starting ngrok tunnel on port $port..."
    ngrok http $port --log=stdout > /tmp/ngrok_chatbot.log 2>&1 &
    NGROK_PID=$!

    # Wait up to 8 seconds for tunnel to be established
    local attempts=0
    local public_url=""
    while [ $attempts -lt 16 ]; do
        sleep 0.5
        public_url=$(curl -s http://localhost:4040/api/tunnels 2>/dev/null \
            | python3 -c "import sys,json; data=json.load(sys.stdin); print(data['tunnels'][0]['public_url'])" 2>/dev/null)
        if [ -n "$public_url" ]; then
            break
        fi
        attempts=$((attempts + 1))
    done

    if [ -n "$public_url" ]; then
        echo ""
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo "  🌐 ngrok Public URL:  $public_url"
        echo "  📖 API Docs:          $public_url/docs"
        echo "  🏥 Health Check:      $public_url/health"
        echo "  📊 ngrok Dashboard:   http://localhost:4040"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo ""
    else
        echo "⚠️  Could not retrieve ngrok URL. Check http://localhost:4040 manually."
    fi
}

# Function to start frontend
start_frontend() {
    if [ ! -d "frontend" ]; then
        echo "⚠️  frontend/ directory not found — skipping frontend startup."
        return 0
    fi

    if [ ! -d "frontend/node_modules" ]; then
        echo "✓ Installing frontend dependencies..."
        cd frontend && npm install --no-fund && cd ..
    fi
    
    echo "✓ Starting React frontend..."
    echo ""

    # Ensure Vite can write temp/cache files even when /tmp is restricted
    export TMPDIR="${PWD}/frontend/.tmp"
    mkdir -p "$TMPDIR"

    if [ "$USE_LOCAL" = true ]; then
        FRONTEND_HOST="localhost"
        FRONTEND_URL="http://localhost:3003"
        export VITE_API_URL="http://localhost:8010"
    else
        FRONTEND_HOST="0.0.0.0"
        FRONTEND_URL="http://62.72.41.235:3003"
    fi

    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Frontend UI:  $FRONTEND_URL"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""
    
    if [ "$MODE" = "frontend" ]; then
        cd frontend && npm run dev -- --host "$FRONTEND_HOST" --port 3003
    else
        cd frontend && npm run dev -- --host "$FRONTEND_HOST" --port 3003 &
        FRONTEND_PID=$!
    fi
}

# Cleanup function - handles graceful shutdown
cleanup() {
    echo ""
    echo "🛑 Shutting down..."
    
    # Kill backend if running
    if [ ! -z "$BACKEND_PID" ] && kill -0 $BACKEND_PID 2>/dev/null; then
        echo "  Stopping backend (PID: $BACKEND_PID)..."
        kill -TERM $BACKEND_PID 2>/dev/null
        sleep 1
        kill -0 $BACKEND_PID 2>/dev/null && kill -9 $BACKEND_PID 2>/dev/null
    fi
    
    # Kill frontend if running
    if [ ! -z "$FRONTEND_PID" ] && kill -0 $FRONTEND_PID 2>/dev/null; then
        echo "  Stopping frontend (PID: $FRONTEND_PID)..."
        kill -TERM $FRONTEND_PID 2>/dev/null
        sleep 1
        kill -0 $FRONTEND_PID 2>/dev/null && kill -9 $FRONTEND_PID 2>/dev/null
    fi

    # Kill ngrok if running
    if [ ! -z "$NGROK_PID" ] && kill -0 $NGROK_PID 2>/dev/null; then
        echo "  Stopping ngrok (PID: $NGROK_PID)..."
        kill -TERM $NGROK_PID 2>/dev/null
    fi
    
    # Wait for processes to finish
    wait $BACKEND_PID 2>/dev/null
    wait $FRONTEND_PID 2>/dev/null
    wait $NGROK_PID 2>/dev/null
    
    echo "  ✓ Cleanup complete"
    exit 0
}

# Trap to handle cleanup on signals
trap cleanup SIGINT SIGTERM EXIT

# Start services based on mode
case $MODE in
    backend)
        echo "📡 Starting Backend Only..."
        echo ""
        start_backend
        if [ "$USE_NGROK" = true ]; then
            sleep 2
            start_ngrok 8010
        fi
        ;;
    frontend)
        echo "🎨 Starting Frontend Only..."
        echo ""
        start_frontend
        ;;
    both)
        echo "🔧 Starting Backend and Frontend..."
        echo ""
        start_backend
        if [ "$USE_NGROK" = true ]; then
            sleep 2
            start_ngrok 8010
        fi
        sleep 3
        start_frontend
        ;;
    *)
        echo "✗ Error: Invalid mode '$MODE'"
        echo "  Run './run.sh help' for usage information"
        exit 1
        ;;
esac

# Wait for all background processes
echo ""
echo "✓ Services running. Press Ctrl+C to stop."
echo ""

while true; do
    # Check if backend process is still running (if it was started)
    if [ ! -z "$BACKEND_PID" ] && ! kill -0 $BACKEND_PID 2>/dev/null; then
        echo "⚠️  Backend process died. Cleaning up..."
        cleanup
    fi
    
    # Check if frontend process is still running (if it was started)
    if [ ! -z "$FRONTEND_PID" ] && ! kill -0 $FRONTEND_PID 2>/dev/null; then
        echo "⚠️  Frontend process died. Backend will continue running."
        FRONTEND_PID=""
    fi
    
    sleep 1
done