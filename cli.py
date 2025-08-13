import typer
from typing import Optional
from rich import print
from rich.panel import Panel
from rich.table import Table
from rich.progress import Progress
import sys # Import sys for exiting

from auth import AuthManager
from githubs import GitHubManager
from chroma import VectorDBManager
from utils.tree import display_repo_tree
# No need to load plugins dynamically in this menu-driven approach
# from .plugins import load_plugins

# Initialize managers globally
auth_manager = AuthManager()
vector_db = VectorDBManager()
github_manager: Optional[GitHubManager] = None # Will be set after login/token set

def get_github_manager_instance() -> GitHubManager:
    """Get or create GitHubManager instance with proper authentication.
    This version is adapted for the menu-driven flow, raising an error
    if not authenticated, which the menu loop will catch.
    """
    global github_manager
    
    if github_manager is not None:
        return github_manager
    
    username = auth_manager.get_current_user()
    if not username:
        raise ValueError("You must be logged in to perform this action.")
    
    github_token = auth_manager.get_github_token(username)
    if not github_token:
        raise ValueError("GitHub token not set. Please set your token first.")
    
    try:
        github_manager = GitHubManager(github_token)
        return github_manager
    except Exception as e:
        raise ValueError(f"Error initializing GitHub client: {e}")

def display_main_menu(logged_in_user: Optional[str]) -> None:
    """Displays the main menu options."""
    print(Panel.fit("[bold blue]GitHub Vector CLI Menu[/bold blue]"))
    if logged_in_user:
        print(f"Logged in as: [green]{logged_in_user}[/green]")
        print("\n[bold yellow]GitHub Operations:[/bold yellow]")
        print("1. List Repositories")
        print("2. Select Repository")
        print("3. Index Selected Repository")
        print("4. Search Indexed Repositories (Keyword)")
        print("5. Semantic Search Indexed Repositories")
        print("6. Set GitHub Personal Access Token")
        print("7. Logout")
    else:
        print("\n[bold yellow]Authentication:[/bold yellow]")
        print("1. Login")
        print("2. Register")
    print("0. Exit")
    print("-" * 30)

def handle_register():
    """Handles user registration."""
    print("\n--- Register ---")
    username = input("Enter username: ")
    password = input("Enter password (hidden): ") # getpass.getpass() is better for production
    
    if auth_manager.register(username, password):
        print(f"[green]Successfully registered user {username}[/green]")
    else:
        print(f"[red]Username {username} already exists[/red]")

def handle_login():
    """Handles user login."""
    global github_manager
    print("\n--- Login ---")
    username = input("Enter username: ")
    password = input("Enter password (hidden): ") # getpass.getpass() is better for production
    
    if auth_manager.login(username, password):
        github_manager = None # Reset manager to ensure fresh state
        print(f"[green]Successfully logged in as {username}[/green]")
        token = auth_manager.get_github_token(username)
        if token:
            try:
                github_manager = GitHubManager(token)
                print("[green]GitHub token loaded automatically[/green]")
            except Exception as e:
                print(f"[yellow]Warning: Could not initialize GitHub client with saved token: {e}[/yellow]")
    else:
        print("[red]Invalid username or password[/red]")

def handle_logout():
    """Handles user logout."""
    global github_manager
    auth_manager.logout()
    github_manager = None
    print("[green]Successfully logged out[/green]")

def handle_set_github_token():
    """Handles setting GitHub personal access token."""
    global github_manager
    username = auth_manager.get_current_user()
    if not username:
        print("[red]You must be logged in to set a GitHub token[/red]")
        return
    
    token = input("Enter GitHub Personal Access Token (hidden): ") # getpass.getpass() is better
    auth_manager.set_github_token(username, token)
    try:
        github_manager = GitHubManager(token)
        print("[green]GitHub token set successfully[/green]")
    except Exception as e:
        print(f"[red]Error initializing GitHub client with new token: {e}[/red]")

def handle_list_repos():
    """Handles listing GitHub repositories."""
    try:
        manager = get_github_manager_instance()
        repos = manager.get_repos()
        
        table = Table(title="Your GitHub Repositories")
        table.add_column("Repository Name", style="cyan")
        
        if not repos:
            print("[yellow]No repositories found.[/yellow]")
            return

        for repo in repos:
            table.add_row(repo)
        
        print(table)
    except ValueError as e:
        print(f"[red]Error: {e}[/red]")
    except Exception as e:
        print(f"[red]An unexpected error occurred: {e}[/red]")

def handle_select_repo():
    """Handles selecting a repository."""
    try:
        manager = get_github_manager_instance()
        repo_name = input("Enter repository name to select: ")
        manager.set_current_repo(repo_name)
        print(f"[green]Selected repository: {repo_name}[/green]")
        display_repo_tree(manager)
    except ValueError as e:
        print(f"[red]Error: {e}[/red]")
    except Exception as e:
        print(f"[red]An unexpected error occurred: {e}[/red]")

def handle_index_repo():
    """Handles indexing the selected repository."""
    try:
        manager = get_github_manager_instance()
        if not manager.current_repo:
            print("[red]No repository selected. Use 'Select Repository' first.[/red]")
            return
        
        repo_name = manager.current_repo.name
        print(f"[yellow]Indexing repository {repo_name}...[/yellow]")
        
        with Progress() as progress:
            task = progress.add_task("[cyan]Indexing...", total=100)
            
            contents = manager._get_all_contents(manager.current_repo)
            if not contents:
                print("[yellow]No files found in the repository to index.[/yellow]")
                progress.update(task, completed=100)
                return

            documents = {}
            for i, content in enumerate(contents):
                try:
                    # Ensure content is a file and not too large/binary
                    if content.type == "file" and content.size < 1024 * 1024 * 10: # Limit to 5MB for example
                        file_content = content.decoded_content.decode("utf-8", errors='ignore')
                        documents[content.path] = file_content
                    else:
                        print(f"[yellow]Skipping {content.path} (not a file or too large/binary).[/yellow]")
                    progress.update(task, advance=(100/len(contents)))
                except Exception as e:
                    print(f"[red]Error processing {content.path}: {e}[/red]")
                    continue
            
            if documents:
                vector_db.store_repository(repo_name, documents)
                print(f"[green]Successfully indexed repository {repo_name}[/green]")
            else:
                print("[yellow]No suitable files were found or processed for indexing.[/yellow]")

    except ValueError as e:
        print(f"[red]Error: {e}[/red]")
    except Exception as e:
        print(f"[red]An unexpected error occurred during indexing: {e}[/red]")

def handle_search():
    """Handles keyword search across indexed repositories."""
    print("\n--- Keyword Search ---")
    query = input("Enter search query: ")
    repo_name_filter = input("Filter by repository name (leave blank for all): ")
    repo_name_filter = repo_name_filter if repo_name_filter else None

    try:
        results = vector_db.search_repository(query, repo_name_filter)
        
        if not results:
            print("[yellow]No results found[/yellow]")
            return
        
        table = Table(title="Search Results")
        table.add_column("Repository", style="cyan")
        table.add_column("File Path", style="magenta")
        table.add_column("Similarity", style="green")
        table.add_column("Preview", style="yellow")
        
        for result in results:
            preview = result['content'][:50] + "..." if len(result['content']) > 50 else result['content']
            similarity = f"{1 - result['distance']:.2%}"
            table.add_row(
                result['repo'],
                result['path'],
                similarity,
                preview
            )
        
        print(table)
    except Exception as e:
        print(f"[red]Error during search: {e}[/red]")

def handle_semantic_search():
    """Handles semantic search across indexed repositories."""
    print("\n--- Semantic Search ---")
    query = input("Enter semantic search query: ")
    repo_name_filter = input("Filter by repository name (leave blank for all): ")
    repo_name_filter = repo_name_filter if repo_name_filter else None
    limit_str = input("Number of results to return (default 5): ")
    limit = int(limit_str) if limit_str.isdigit() else 5

    try:
        results = vector_db.search_repository(query, repo_name_filter, limit)
        
        if not results:
            print("[yellow]No results found[/yellow]")
            return
        
        table = Table(title="Semantic Search Results")
        table.add_column("Score", style="green")
        table.add_column("Repository", style="cyan")
        table.add_column("File Path", style="magenta")
        table.add_column("Preview", style="yellow")
        
        for result in results:
            score = f"{1 - result['distance']:.2%}"
            preview = result['content'][:100] + "..." if len(result['content']) > 100 else result['content']
            table.add_row(
                score,
                result['repo'],
                result['path'],
                preview
            )
        
        print(table)
    except Exception as e:
        print(f"[red]Error during semantic search: {e}[/red]")

def run_application():
    """Main loop for the menu-driven application."""
    global github_manager
    
    # Initial check for existing session
    username = auth_manager.get_current_user()
    if username:
        github_token = auth_manager.get_github_token(username)
        if github_token:
            try:
                github_manager = GitHubManager(github_token)
                print(Panel.fit(f"Welcome back [bold green]{username}[/bold green]! You are already logged in."))
            except Exception as e:
                print(f"[yellow]Warning: Could not initialize GitHub client with saved token: {e}[/yellow]")
        else:
            print(Panel.fit(f"Welcome back [bold green]{username}[/bold green]! Please set your GitHub token."))
    else:
        print(Panel.fit("[bold blue]Welcome to GitHub Vector CLI![/bold blue]"))

    while True:
        current_user = auth_manager.get_current_user()
        display_main_menu(current_user)
        
        choice = input("Enter your choice: ").strip()
        
        if current_user: # Logged-in user menu
            if choice == '1':
                handle_list_repos()
            elif choice == '2':
                handle_select_repo()
            elif choice == '3':
                handle_index_repo()
            elif choice == '4':
                handle_search()
            elif choice == '5':
                handle_semantic_search()
            elif choice == '6':
                handle_set_github_token()
            elif choice == '7':
                handle_logout()
            elif choice == '0':
                print("[green]Exiting application. Goodbye![/green]")
                sys.exit(0)
            else:
                print("[red]Invalid choice. Please try again.[/red]")
        else: # Not logged-in user menu
            if choice == '1':
                handle_login()
            elif choice == '2':
                handle_register()
            elif choice == '0':
                print("[green]Exiting application. Goodbye![/green]")
                sys.exit(0)
            else:
                print("[red]Invalid choice. Please try again.[/red]")
        
        input("\nPress Enter to continue...") # Pause for user to read output

if __name__ == "__main__":
    run_application()

