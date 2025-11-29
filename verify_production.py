from sqlalchemy import select, func
from sqlalchemy.orm import Session
from database import engine
from models import Edge, Node

def check():
    print("--- CONNECTING TO PRODUCTION DB ---")
    try:
        with Session(engine) as session:
            # 1. Count Nodes
            node_count = session.scalar(select(func.count(Node.id)))
            print(f"Nodes: {node_count}")
            
            # 2. Count Edges
            edge_count = session.scalar(select(func.count(Edge.id)))
            print(f"Edges: {edge_count}")
            
            # 3. Sanity Check
            if node_count > 0 and edge_count > 0:
                print("✅ DATA INTEGRITY PASS")
            else:
                print("❌ DATA INTEGRITY FAIL")

            # 4. Peek at data
            dangerous_edge = session.scalar(select(Edge).order_by(Edge.total_crime.desc()).limit(1))
            if dangerous_edge:
                print(f"\nMost Dangerous Street: {dangerous_edge.name}")
                print(f"Total Crime: {dangerous_edge.total_crime}")
                
    except Exception as e:
        print(f"❌ CONNECTION FAIL: {e}")

if __name__ == "__main__":
    check()